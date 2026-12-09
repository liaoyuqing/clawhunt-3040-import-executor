"""Enqueue the formal import job onto the arq queue.

A lightweight arq pool is created per enqueue call and closed right away; the
persistent worker pool lives in the separately started arq process.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List

from arq import create_pool
from arq.connections import RedisSettings

from app.config import Settings, get_settings
from app.worker.tasks import health_check, run_import_task

_FUNCTIONS: List[Any] = [run_import_task, health_check]


@dataclass
class WorkerSettings:
    """arq worker settings; the Redis endpoint is read from the environment."""

    functions: List[Any] = field(default_factory=lambda: list(_FUNCTIONS))
    redis_settings: Any = field(init=False, default=None)
    keep_result: int = 3600
    max_tries: int = 1
    on_startup: Any = None
    on_shutdown: Any = None

    def __post_init__(self) -> None:
        self.redis_settings = RedisSettings.from_dsn(get_settings().redis_url)


def build_worker_settings(settings: Settings) -> WorkerSettings:
    return WorkerSettings()


async def enqueue_commit(redis_client, batch_id: str, skip_error_rows: bool) -> str:
    settings = get_settings()
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        job = await pool.enqueue_job("run_import_task", batch_id, skip_error_rows)
        return str(job)
    finally:
        await pool.close()
