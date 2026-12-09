"""Redis source lock: one committing batch per org_id + source_type.

The lock is acquired with SET NX and renewed on every chunk commit.  Both the
renew and the release are compare-and-act Lua scripts that check the current
owner first, so a process can never extend or delete a lock that now belongs
to another batch.
"""
from __future__ import annotations

from typing import Optional

import redis

LOCK_PREFIX = "import:lock:"

_RENEW_SCRIPT = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('expire', KEYS[1], ARGV[2]) end return 0"
_RELEASE_SCRIPT = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"


def lock_key(org_id: str, source_type: str) -> str:
    return LOCK_PREFIX + org_id + ":" + source_type


def acquire(client, org_id: str, source_type: str, batch_id: str, ttl_seconds: int) -> bool:
    return bool(client.set(lock_key(org_id, source_type), batch_id, nx=True, ex=ttl_seconds))


def renew(client, org_id: str, source_type: str, batch_id: str, ttl_seconds: int) -> bool:
    """Extend the lock TTL only while this batch still owns it."""

    return bool(
        client.eval(
            _RENEW_SCRIPT,
            1,
            lock_key(org_id, source_type),
            batch_id,
            ttl_seconds,
        )
    )


def holder(client, org_id: str, source_type: str) -> Optional[str]:
    value = client.get(lock_key(org_id, source_type))
    return None if value is None else str(value)


def ttl(client, org_id: str, source_type: str) -> int:
    return int(client.ttl(lock_key(org_id, source_type)))


def release(client, org_id: str, source_type: str, batch_id: str) -> int:
    """Delete the lock only while this batch still owns it."""

    return int(client.eval(_RELEASE_SCRIPT, 1, lock_key(org_id, source_type), batch_id))
