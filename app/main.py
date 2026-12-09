"""FastAPI application entrypoint for the formal import executor."""
from __future__ import annotations

import redis as redis_lib
from fastapi import FastAPI

from app.api.import_batches import router as import_router
from app.config import Settings, get_settings
from app.db import Database



def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = Database(settings.database_url, settings.schema)
    db.ensure_schema()
    redis_client = redis_lib.Redis.from_url(settings.redis_url, decode_responses=True)

    app = FastAPI(title="Member Space Formal Import Executor", version="1.0.0")
    app.state.settings = settings
    app.state.db = db
    app.state.redis = redis_client
    app.include_router(import_router)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
