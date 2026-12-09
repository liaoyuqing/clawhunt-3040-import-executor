"""Runtime configuration for the formal import executor.

Every connection parameter is read from environment variables.  Credentials
are supplied by the deployment environment at run time and never live in this
repository, the delivery note or any log file.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Immutable snapshot of the executor settings for one process."""

    database_url: str
    redis_url: str
    schema: str
    chunk_size: int
    lock_ttl_seconds: int
    rollback_days: int
    max_failure_message_len: int
    committed_by: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.environ.get("IMPORT_DATABASE_URL", ""),
            redis_url=os.environ.get("IMPORT_REDIS_URL", ""),
            schema=os.environ.get("IMPORT_SCHEMA", "imp3040"),
            chunk_size=_env_int("IMPORT_CHUNK_SIZE", 500),
            lock_ttl_seconds=_env_int("IMPORT_LOCK_TTL_SECONDS", 1800),
            rollback_days=_env_int("IMPORT_ROLLBACK_DAYS", 7),
            max_failure_message_len=_env_int("IMPORT_MAX_FAILURE_MESSAGE_LEN", 500),
            committed_by=os.environ.get("IMPORT_COMMITTED_BY", "import-worker"),
        )


def get_settings() -> Settings:
    return Settings.from_env()
