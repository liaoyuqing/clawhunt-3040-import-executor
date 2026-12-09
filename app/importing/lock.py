"""Redis source lock: one committing batch per org_id + source_type.

The lock is acquired with SET NX and renewed (EXPIRE) on every chunk commit.
Release is compare-and-delete through a Lua script so a crashed holder can never
delete a lock that now belongs to another batch.
"""
from __future__ import annotations

from typing import Optional

import redis

LOCK_PREFIX = "import:lock:"

_RELEASE_SCRIPT = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"


def lock_key(org_id: str, source_type: str) -> str:
    return LOCK_PREFIX + org_id + ":" + source_type


def acquire(client, org_id: str, source_type: str, batch_id: str, ttl_seconds: int) -> bool:
    return bool(client.set(lock_key(org_id, source_type), batch_id, nx=True, ex=ttl_seconds))


def renew(client, org_id: str, source_type: str, ttl_seconds: int) -> bool:
    return bool(client.expire(lock_key(org_id, source_type), ttl_seconds))


def holder(client, org_id: str, source_type: str) -> Optional[str]:
    value = client.get(lock_key(org_id, source_type))
    return None if value is None else str(value)


def ttl(client, org_id: str, source_type: str) -> int:
    return int(client.ttl(lock_key(org_id, source_type)))


def release(client, org_id: str, source_type: str, batch_id: str) -> int:
    return int(client.eval(_RELEASE_SCRIPT, 1, lock_key(org_id, source_type), batch_id))
