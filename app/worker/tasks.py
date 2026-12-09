"""arq task that performs the chunked formal import.

The task is resumable: it re-reads import_batch.last_committed_row_no and
continues from the next row.  The lock is re-acquired with re-entry semantics,
so a restarted worker keeps the lease it already owns.
"""
from __future__ import annotations

import logging
from typing import Any, Dict

import redis as redis_lib

from app.config import get_settings
from app.db import Database
from app.importing.executor import prepare_commit, run_import

logger = logging.getLogger("import.worker")


async def run_import_task(ctx: Dict[str, Any], batch_id: str, skip_error_rows: bool) -> Dict[str, Any]:
    settings = get_settings()
    redis_client = redis_lib.Redis.from_url(settings.redis_url, decode_responses=True)
    db = Database(settings.database_url, settings.schema)
    db.ensure_schema()
    try:
        with db.session() as session:
            batch = prepare_commit(session, batch_id, skip_error_rows, redis_client, settings)
            outcome = run_import(session, batch, skip_error_rows, redis_client, settings)
            return {
                "batch_id": outcome.batch_id,
                "status": outcome.status,
                "processed_rows": outcome.processed_rows,
                "created_count": outcome.created_count,
                "updated_count": outcome.updated_count,
                "skipped_rows": outcome.skipped_rows,
                "checkpoint": outcome.checkpoint,
                "blocks_committed": outcome.blocks_committed,
            }
    finally:
        redis_client.close()
        db.dispose()


async def health_check(ctx: Dict[str, Any]) -> Dict[str, str]:
    return {"status": "ok"}
