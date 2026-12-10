"""Offline tests for the chunked import loop: memory only, no database, no Redis.

These exercise app.importing.engine.drive_import -- the exact loop the
PostgreSQL executor calls -- against the in-memory store and lock helpers used
by scripts/offline_demo.py.  The module is marked "offline" so the shared
database fixture is skipped and the file runs on any machine with the declared
dependencies installed.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import offline_demo as demo  # noqa: E402

from app.importing.engine import STATUS_PARTIALLY_FAILED, ProcessCrash, drive_import  # noqa: E402
from app.importing.policy import plan_chunks  # noqa: E402

pytestmark = pytest.mark.offline

LOCK_KEY = demo.KEY


def _store_with_existing_rows(count=35, existing=5):
    payloads = demo.payloads_of(count)
    store = demo.MemoryStore()
    store.seed(payloads[:existing])
    return payloads, store


def _scenario_normal_run():
    payloads, store = _store_with_existing_rows()
    lock = demo.MemoryLock()
    assert lock.acquire(LOCK_KEY, "batch-A", demo.LOCK_TTL_SECONDS)

    result = drive_import(
        plan_chunks(35, 0, 10),
        lambda start, end: store.commit_block(payloads, start, end),
        checkpoint=0,
        on_progress=demo.progress_writer(store, 35),
        on_renew=lambda: lock.renew(LOCK_KEY, "batch-A", demo.LOCK_TTL_SECONDS),
    )

    assert result["status"] == "committed"
    assert result["blocks_committed"] == 4
    assert result["checkpoint"] == 35
    assert (result["created"], result["updated"], result["skipped"]) == (30, 5, 0)
    assert store.block_ends == [10, 20, 30, 35]
    assert len(store.rows) == len(store.log) == 35


def _scenario_crash_and_resume():
    payloads, store = _store_with_existing_rows()
    lock = demo.MemoryLock()
    assert lock.acquire(LOCK_KEY, "batch-A", demo.LOCK_TTL_SECONDS)

    with pytest.raises(ProcessCrash):
        drive_import(
            plan_chunks(35, 0, 10),
            lambda start, end: store.commit_block(payloads, start, end),
            checkpoint=0,
            crash_after_blocks=3,
            on_progress=demo.progress_writer(store, 35),
            on_renew=lambda: lock.renew(LOCK_KEY, "batch-A", demo.LOCK_TTL_SECONDS),
        )

    # The three committed blocks survive the crash: row data, change log and
    # the checkpoint reader all see exactly 30 rows.
    assert store.progress["processed"] == 30
    assert len(store.rows) == 30
    assert len(store.log) == 30
    assert lock.renew(LOCK_KEY, "batch-A", demo.LOCK_TTL_SECONDS)

    resumed = drive_import(
        plan_chunks(35, store.progress["processed"], 10),
        lambda start, end: store.commit_block(payloads, start, end),
        checkpoint=store.progress["processed"],
        on_progress=demo.progress_writer(store, 35),
        on_renew=lambda: lock.renew(LOCK_KEY, "batch-A", demo.LOCK_TTL_SECONDS),
    )

    assert resumed["checkpoint"] == 35
    assert len(store.rows) == 35 == len(set(store.rows))
    assert len(store.log) == 35
    assert sum(1 for entry in store.log if entry["op"] == "insert") == 30
    assert sum(1 for entry in store.log if entry["op"] == "update") == 5


def _scenario_replay_writes_nothing():
    payloads, store = _store_with_existing_rows()
    first = drive_import(
        plan_chunks(35, 0, 10),
        lambda start, end: store.commit_block(payloads, start, end),
        checkpoint=0,
    )
    assert first["checkpoint"] == 35

    rows_before, log_before = len(store.rows), len(store.log)
    replay = drive_import(
        plan_chunks(35, 10, 10),
        lambda start, end: store.commit_block(payloads, start, end),
        checkpoint=10,
    )

    assert replay["created"] == 0 and replay["updated"] == 0
    assert len(store.rows) == rows_before == 35
    assert len(store.log) == log_before == 35
    assert [entry["seq"] for entry in store.log] == list(range(1, 36))


def _scenario_block_failure():
    payloads = demo.payloads_of(45)
    store = demo.MemoryStore(fail_at_start=31)
    lock = demo.MemoryLock()
    assert lock.acquire(LOCK_KEY, "batch-B", demo.LOCK_TTL_SECONDS)
    assert lock.renew(LOCK_KEY, "batch-C", demo.LOCK_TTL_SECONDS) is False
    assert lock.release(LOCK_KEY, "batch-C") is False

    result = drive_import(
        plan_chunks(45, 0, 10),
        lambda start, end: store.commit_block(payloads, start, end),
        checkpoint=0,
        on_progress=demo.progress_writer(store, 45),
        on_renew=lambda: lock.renew(LOCK_KEY, "batch-B", demo.LOCK_TTL_SECONDS),
    )

    assert result["status"] == STATUS_PARTIALLY_FAILED
    assert result["blocks_committed"] == 3
    assert result["checkpoint"] == 30
    assert result["failure_block"]["block_start"] == 31
    assert result["failure_block"]["block_end"] == 40
    assert result["failure_block"]["error_type"] == "BlockFailure"
    # No block after the failed one ran, and the failed block left no rows.
    assert store.block_ends == [10, 20, 30]
    assert len(store.rows) == 30
    assert lock.release(LOCK_KEY, "batch-B") is True
    assert lock.holder(LOCK_KEY) is None


def test_offline_executor_scenarios():
    """One entry point: the four scenarios drive engine.drive_import in memory.

    Each scenario asserts its own numbers; a failure points at the scenario
    helper in the traceback.  scripts/offline_demo.py runs the same helpers'
    logic and prints the same numbers for a human reader.
    """

    _scenario_normal_run()
    _scenario_crash_and_resume()
    _scenario_replay_writes_nothing()
    _scenario_block_failure()
