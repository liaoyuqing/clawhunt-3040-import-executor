"""Redis progress checkpoint for a running import.

Key layout: import:progress:{batch_id} -> hash with processed / total / percent.
"""
from __future__ import annotations

from typing import Any, Dict

import redis

PROGRESS_PREFIX = "import:progress:"
PROGRESS_TTL_SECONDS = 86400


def progress_key(batch_id: str) -> str:
    return PROGRESS_PREFIX + batch_id


def write(client, batch_id: str, processed: int, total: int) -> Dict[str, Any]:
    percent = round(processed / total * 100, 2) if total else 0.0
    payload = {"processed": processed, "total": total, "percent": percent}
    client.hset(progress_key(batch_id), mapping=payload)
    client.expire(progress_key(batch_id), PROGRESS_TTL_SECONDS)
    return payload


def read(client, batch_id: str) -> Dict[str, Any]:
    raw = client.hgetall(progress_key(batch_id))
    if not raw:
        return {}
    return {
        "processed": int(raw.get("processed", 0)),
        "total": int(raw.get("total", 0)),
        "percent": float(raw.get("percent", 0.0)),
    }


def clear(client, batch_id: str) -> None:
    client.delete(progress_key(batch_id))
