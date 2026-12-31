"""Production WSGI entry point for IntelliVendor (Gunicorn / PythonAnywhere)."""

from __future__ import annotations

from app import app, get_ml_assets
from db import init_db, query_one
from seed_demo import seed

init_db()
# Seed demo records automatically on a brand-new empty cloud container
try:
    if (query_one("SELECT COUNT(*) AS c FROM users") or {}).get("c", 0) == 0:
        seed()
except Exception:
    seed()

get_ml_assets()

application = app
