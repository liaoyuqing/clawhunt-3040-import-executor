"""Offline self-test of the import executor (standard library only).

This runs app.importing.engine.drive_import -- the same orchestration loop the
PostgreSQL executor uses -- against an in-memory store and an in-memory source
lock.  No database, no Redis, no third-party package: every number printed is
produced by the shipped engine, and a failed expectation aborts with a
traceback (exit code 1) rather than printing a success line.

Run: python scripts/offline_demo.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.importing.engine import STATUS_PARTIALLY_FAILED, ProcessCrash, drive_import
from app.importing.fingerprint import compute_row_digest
from app.importing.policy import is_skippable, plan_chunks

LOCK_TTL_SECONDS = 1800
KEY = "org-demo:member_space"


class MemoryLock:
    """In-memory twin of the Redis lock: SET NX plus compare-and-act renew/release.

    Every successful renew is appended to self.calls so a scenario can assert
    the lease is renewed once BEFORE a chunk commits and once after it.
    """

    def __init__(self):
        self.state = {}
        self.ttl = {}
        self.calls = []

    def acquire(self, key, owner, ttl):
        if key in self.state:
            return False
        self.state[key] = owner
        self.ttl[key] = ttl
        return True

    def renew(self, key, owner, ttl):
        if self.state.get(key) != owner:
            return False
        self.ttl[key] = ttl
        self.calls.append("renew")
        return True

    def release(self, key, owner):
        if self.state.get(key) != owner:
            return False
        del self.state[key]
        self.ttl.pop(key, None)
        return True

    def holder(self, key):
        return self.state.get(key)

    def publish_progress(self, events):
        """Stand-in for the Redis progress hash write performed after a commit."""
        events.append("progress")


class BlockFailure(Exception):
    """Raised by the fake store to model a chunk that cannot be committed."""


class MemoryStore:
    """In-memory business table plus change log, committed one block at a time."""

    def __init__(self, fail_at_start=0, events=None):
        self.rows = {}
        self.log = []
        self.progress = {}
        self.block_ends = []
        self.fail_at_start = fail_at_start
        self.commits = 0
        self.events = events if events is not None else []

    def seed(self, payloads):
        for payload in payloads:
            self.rows[payload["natural_key"]] = dict(payload)

    def commit_block(self, payloads, start, end, skip_error_rows=True):
        if self.fail_at_start and start == self.fail_at_start:
            raise BlockFailure("storage rejected the block starting at row " + str(start))
        staged_rows = {}
        staged_log = []
        created = updated = skipped = 0
        # Replay is keyed by row number AND payload digest, mirroring the
        # change log's unique key: a row whose content changed is a new change.
        logged = {(entry["row_no"], entry["row_digest"]) for entry in self.log}
        for row_no in range(start, end + 1):
            payload = payloads[row_no - 1]
            if is_skippable(payload["status"], skip_error_rows):
                skipped += 1
                continue
            if payload["status"] == "error":
                raise BlockFailure("blocking error row " + str(row_no))
            digest = compute_row_digest(payload)
            if (row_no, digest) in logged:
                continue
            key = payload["natural_key"]
            before = dict(self.rows[key]) if key in self.rows else None
            op = "update" if (key in self.rows or key in staged_rows) else "insert"
            staged_rows[key] = dict(payload)
            staged_log.append(
                {
                    "row_no": row_no,
                    "op": op,
                    "before_snapshot": before,
                    "row_digest": digest,
                    "seq": len(self.log) + len(staged_log) + 1,
                }
            )
            if op == "insert":
                created += 1
            else:
                updated += 1
        # The block becomes visible only after every row of it succeeded.
        self.rows.update(staged_rows)
        self.log.extend(staged_log)
        self.block_ends.append(end)
        self.commits += 1
        self.events.append("commit")
        return created, updated, skipped


def payloads_of(count, prefix="NK", error_rows=()):
    return [
        {
            "row_no": row_no,
            "natural_key": prefix + "-" + str(row_no),
            "status": "error" if row_no in error_rows else "ok",
        }
        for row_no in range(1, count + 1)
    ]


def progress_writer(store, total):
    def on_progress(end):
        store.progress = {
            "processed": end,
            "total": total,
            "percent": round(end * 100.0 / total, 2) if total else 100.0,
        }

    return on_progress


def guarded_commit(store, lock, owner, payloads, events, mark_key):
    """Renew the lease first, then commit, then publish progress.

    This is the ordering the PostgreSQL executor uses: commit_chunk renews before
    it writes anything, so the lease always covers the commit that follows; the
    post-commit renewal belongs to the engine's on_renew hook and therefore runs
    outside commit_block.
    """

    def commit_block(start, end):
        # 1) renew first: the lease must cover the commit that follows
        if not lock.renew(mark_key, owner, LOCK_TTL_SECONDS):
            raise BlockFailure("lease lost before block " + str(start))
        events.append("renew_before_commit")
        # 2) commit this block
        created, updated, skipped = store.commit_block(payloads, start, end)
        events.append("commit_done")
        # 3) publish progress
        lock.publish_progress(events)
        return created, updated, skipped

    return commit_block


def main():
    print("Offline executor self-test: engine.drive_import over in-memory store and lock")
    print("change log replay key: (batch_id, row_no, row_digest)")

    # Scenario 1: a normal run of 35 rows in blocks of 10, rows 1-5 already exist.
    payloads = payloads_of(35)
    events = []
    store = MemoryStore(events=events)
    store.seed(payloads[:5])
    lock = MemoryLock()
    assert lock.acquire(KEY, "batch-A", LOCK_TTL_SECONDS)
    normal = drive_import(
        plan_chunks(35, 0, 10),
        guarded_commit(store, lock, "batch-A", payloads, events, KEY),
        checkpoint=0,
        on_progress=progress_writer(store, 35),
        on_renew=lambda: lock.renew(KEY, "batch-A", LOCK_TTL_SECONDS),
    )
    assert normal["checkpoint"] == 35 and normal["blocks_committed"] == 4
    assert (normal["created"], normal["updated"], normal["skipped"]) == (30, 5, 0)
    first_block = events[:4]
    assert first_block == [
        "renew_before_commit",
        "commit",
        "commit_done",
        "progress",
    ], first_block
    assert lock.calls and lock.calls[0] == "renew"
    # Per block: one renew before the commit (commit_block) and one renew after
    # the progress write (engine on_renew).  Four blocks, so eight renewals.
    assert len(lock.calls) == 2 * 4, lock.calls
    print(
        "scenario 1 normal: blocks=%d checkpoint=%d created=%d updated=%d skipped=%d"
        % (normal["blocks_committed"], normal["checkpoint"], normal["created"],
           normal["updated"], normal["skipped"])
    )
    print("scenario 1 lease: renew_before_commit=True renews=%d (2 per block)" % len(lock.calls))

    # Scenario 2: the process disappears right after block 3 commits.
    payloads = payloads_of(35)
    events = []
    store = MemoryStore(events=events)
    store.seed(payloads[:5])
    crashed = None
    try:
        drive_import(
            plan_chunks(35, 0, 10),
            guarded_commit(store, lock, "batch-A", payloads, events, KEY),
            checkpoint=0,
            crash_after_blocks=3,
            on_progress=progress_writer(store, 35),
            on_renew=lambda: lock.renew(KEY, "batch-A", LOCK_TTL_SECONDS),
        )
    except ProcessCrash as exc:
        crashed = str(exc)
    assert crashed is not None and store.progress["processed"] == 30 and len(store.rows) == 30
    print(
        "scenario 2 crash after block 3: checkpoint=%d rows=%d progress=%d/%d"
        % (store.progress["processed"], len(store.rows), store.progress["processed"],
           store.progress["total"])
    )

    resumed = drive_import(
        plan_chunks(35, store.progress["processed"], 10),
        guarded_commit(store, lock, "batch-A", payloads, events, KEY),
        checkpoint=store.progress["processed"],
        on_progress=progress_writer(store, 35),
        on_renew=lambda: lock.renew(KEY, "batch-A", LOCK_TTL_SECONDS),
    )
    created_total = sum(1 for entry in store.log if entry["op"] == "insert")
    updated_total = sum(1 for entry in store.log if entry["op"] == "update")
    assert resumed["checkpoint"] == 35 and len(store.rows) == 35 == len(set(store.rows))
    assert (created_total, updated_total) == (30, 5)
    print(
        "scenario 2 resume: final_checkpoint=%d rows=%d keys=%d created=%d updated=%d"
        % (resumed["checkpoint"], len(store.rows), len(set(store.rows)), created_total,
           updated_total)
    )

    # Scenario 3: replay a block that was already committed (rewound checkpoint).
    before_rows, before_log = len(store.rows), len(store.log)
    replay = drive_import(
        plan_chunks(35, 10, 10),
        guarded_commit(store, lock, "batch-A", payloads, events, KEY),
        checkpoint=10,
        on_progress=progress_writer(store, 35),
        on_renew=lambda: lock.renew(KEY, "batch-A", LOCK_TTL_SECONDS),
    )
    assert replay["created"] == 0 and replay["updated"] == 0
    assert len(store.rows) == before_rows and len(store.log) == before_log
    print(
        "scenario 3 replay from checkpoint 10: rows=%d keys=%d delta_created=%d delta_updated=%d"
        % (len(store.rows), len(set(store.rows)), replay["created"], replay["updated"])
    )

    # Scenario 4: block 4 fails; later blocks must not run and the lock is released.
    payloads = payloads_of(45)
    events = []
    store = MemoryStore(fail_at_start=31, events=events)
    lock = MemoryLock()
    assert lock.acquire(KEY, "batch-B", LOCK_TTL_SECONDS)
    foreign_renew = lock.renew(KEY, "batch-C", LOCK_TTL_SECONDS)
    foreign_release = lock.release(KEY, "batch-C")
    failed = drive_import(
        plan_chunks(45, 0, 10),
        guarded_commit(store, lock, "batch-B", payloads, events, KEY),
        checkpoint=0,
        on_progress=progress_writer(store, 45),
        on_renew=lambda: lock.renew(KEY, "batch-B", LOCK_TTL_SECONDS),
    )
    assert failed["status"] == STATUS_PARTIALLY_FAILED
    assert failed["failure_block"]["block_start"] == 31
    assert failed["failure_block"]["block_end"] == 40
    assert failed["blocks_committed"] == 3 and store.block_ends == [10, 20, 30]
    released = lock.release(KEY, "batch-B")
    assert released and lock.holder(KEY) is None
    print(
        "scenario 4 failure at block 4: status=%s blocks=%d failed_block=%d-%d rows=%d"
        % (failed["status"], failed["blocks_committed"],
           failed["failure_block"]["block_start"], failed["failure_block"]["block_end"],
           len(store.rows))
    )
    print("scenario 4 lock: foreign_renew=%s foreign_release=%s released=%s holder_after=%s"
          % (foreign_renew, foreign_release, released, lock.holder(KEY))
    )

    print("ALL SCENARIOS OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
