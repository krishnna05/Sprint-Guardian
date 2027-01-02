"""Starlette TestClient sends testserver as its host."""

import os

os.environ["EXTRA_ALLOWED_HOSTS"] = "testserver"
