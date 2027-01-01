"""Application logs use fixed event names and explicitly selected fields."""

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from prometheus_client import CollectorRegistry, Counter, Histogram

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
registry = CollectorRegistry()
requests = Counter(
    "guardian_http_requests",
    "HTTP responses by route and status.",
    ["route", "status"],
    registry=registry,
)
latency = Histogram(
    "guardian_http_duration_seconds", "Elapsed ASGI request time.", ["route"], registry=registry
)
logger = logging.getLogger("guardian")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False


def event(name, *, error=False, **fields):
    record = {
        "time": datetime.now(UTC).isoformat(),
        "event": name,
        "level": "error" if error else "info",
        **fields,
    }
    if request_id.get():
        record["request_id"] = request_id.get()
    logger.log(logging.ERROR if error else logging.INFO, json.dumps(record))


class RequestMetrics:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = perf_counter()
        identifier = uuid4().hex
        token = request_id.set(identifier)
        status = 500

        async def respond(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", identifier.encode()))
            await send(message)

        try:
            await self.app(scope, receive, respond)
        finally:
            elapsed = perf_counter() - started
            # Never use a raw URL, query string or dynamic issue ID as a label.
            route = getattr(scope.get("route"), "path", None) or "unmatched"
            requests.labels(route, str(status)).inc()
            latency.labels(route).observe(elapsed)
            event(
                "http_request",
                route=route,
                status=status,
                error=status >= 500,
                duration_ms=round(elapsed * 1000, 3),
            )
            request_id.reset(token)
