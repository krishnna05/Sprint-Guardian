"""Process-local HTTP limits for the single API replica."""

import asyncio
from collections import OrderedDict, deque
from math import ceil
from threading import Lock
from time import monotonic

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from app.telemetry import event

BODY_LIMIT = 16 * 1024
LIMITS = {"read": 180, "write": 20, "protected": 60}
WINDOW = 60


class RateLimiter:
    """Sliding windows keyed by peer address and a fixed route class."""

    def __init__(self, limits=None, max_keys=4096, clock=monotonic):
        self.limits = limits or LIMITS
        if max_keys < 1 or min(self.limits.values()) < 1:
            raise ValueError("Limits must be positive")
        self.clock = clock
        self.max_keys = max_keys
        self.windows = OrderedDict()
        self.lock = Lock()

    def retry_after(self, peer, group):
        key = (peer, group)
        with self.lock:
            now = self.clock()
            while self.windows:
                oldest = next(iter(self.windows.values()))
                if oldest[-1] > now - WINDOW:
                    break
                self.windows.popitem(last=False)
            if key not in self.windows and len(self.windows) >= self.max_keys:
                return max(1, ceil(oldest[-1] + WINDOW - now))
            hits = self.windows.setdefault(key, deque())
            while hits and hits[0] <= now - WINDOW:
                hits.popleft()
            if len(hits) >= self.limits[group]:
                return max(1, ceil(hits[0] + WINDOW - now))
            hits.append(now)
            self.windows.move_to_end(key)
            return 0


class Guardrails:
    def __init__(self, app, limiter=None, body_timeout=10):
        self.app = app
        self.limiter = limiter or RateLimiter()
        self.body_timeout = body_timeout

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        started = False

        async def respond(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                if path == "/" or path.startswith("/assets/"):
                    headers["Content-Security-Policy"] = (
                        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
                        "base-uri 'none'; form-action 'self'"
                    )
                if not path.startswith("/assets/"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        async def reject(status, detail, headers=None):
            await JSONResponse({"detail": detail}, status, headers)(scope, receive, respond)

        headers = Headers(scope=scope)
        write = scope["method"] not in {"GET", "HEAD", "OPTIONS"}
        if path not in {"/health/live", "/health/ready"} or write:
            peer = (scope.get("client") or ("unknown",))[0]
            protected = (
                path.startswith(("/jira/", "/demo/runs", "/operations/")) or path == "/metrics"
            )
            group = "protected" if protected else "read"
            if write:
                group = "write"
            delay = self.limiter.retry_after(peer, group)
            if delay:
                return await reject(429, "Request limit reached", {"Retry-After": str(delay)})
        if write and headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
            return await reject(403, "Cross-origin writes are disabled")

        size = headers.get("content-length", "0")
        if not size.isascii() or not size.isdigit() or len(size) > 12:
            return await reject(400, "Invalid content length")
        if int(size) > BODY_LIMIT:
            return await reject(413, "Request too large")

        # Bound streamed bodies before the framework parses JSON or runs a handler.
        if write or int(size) or "transfer-encoding" in headers:
            body = bytearray()
            try:
                async with asyncio.timeout(self.body_timeout):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        chunk = message.get("body", b"")
                        if len(body) + len(chunk) > BODY_LIMIT:
                            return await reject(413, "Request too large")
                        body.extend(chunk)
                        if not message.get("more_body"):
                            break
            except TimeoutError:
                return await reject(408, "Request body timed out")
            original = receive
            pending = True

            async def replay():
                nonlocal pending
                if pending:
                    pending = False
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await original()

            receive = replay
        try:
            await self.app(scope, receive, respond)
        except Exception as exc:
            event("request_failed", error=True, error_type=type(exc).__name__)
            if started:
                raise
            await reject(500, "Internal server error")
