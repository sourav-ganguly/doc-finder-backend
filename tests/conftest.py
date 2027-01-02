"""Isolate database and rate-limit settings before importing application routers."""

import os

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["AUTH_RATE_LIMIT"] = "10/minute"
