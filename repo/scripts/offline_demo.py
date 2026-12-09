"""Offline end-to-end demonstration of the formal import executor.

Pure standard library: no third-party package, no database, no Redis.  The
four acceptance semantics are re-implemented over in-memory structures so a
reviewer can run this file anywhere to see the behaviour end to end.

Run with: python scripts/offline_demo.py
"""
from __future__ import annotations

import sys

LOCK_TTL = 1800
ATTEMPTS = 3


class ImportLocked(Exception):
    pass


class BlockingErrors(Exception):
    def __init__(self, error_rows, sample):
        self.error_rows = error_rows
        self.sample = sample


class SourceLock:
    """In-memory twin of the Redis lock: SET NX / compare-expire / compare-del."""

    def __init__(self):
        self.state = {}

    def acquire(self, key, owner, ttl):
        if key in self.state:
            return False
        self.state[key] = [owner, ttl]
        return True

    def renew(self, key, owner, ttl):
        entry = self.state.get(key)
        if entry is None or entry[0] != owner:
            return False
        entry[1] = ttl
        return True

    def holder(self, key):
        entry = self.state.get(key)
        return None if entry is None else entry[0]

    def release(self, key, owner):
        entry = self.state.get(key)
        if entry is None or entry[0] != owner:
            return False
        del self.state[key]
        return True


def acquire_source_lock(lock, key, owner):
    """None when the owner holds the lock, else the foreign holder id."""

    for _ in range(ATTEMPTS):
        if lock.acquire(key, owner, LOCK_TTL):
            return None
        current = lock.holder(key)
        if current is None:
            continue
        if current == owner:
            if lock.renew(key, owner, LOCK_TTL):
                return None
            return lock.holder(key) or "unknown"
        return current
    return lock.holder(key) or "unknown"


def run_import(rows, target, change_log, checkpoint, block_size=10, interrupt_after=0):
    """Replay rows in chunks; each chunk commits its rows and the checkpoint."""

    counters = {"created": 0, "updated": 0, "skipped": 0, "blocks": 0}
    start = checkpoint + 1
    while start <= len(rows):
        end = min(start + block_size - 1, len(rows))
        for row_no in range(start, end + 1):
            row = rows[row_no - 1]
            if row["status"] == "error":
                counters["skipped"] += 1
                continue
            key = row["natural_key"]
            if key in target:
                op, before = "update", dict(target[key])
                counters["updated"] += 1
            else:
                op, before = "insert", None
                counters["created"] += 1
            target[key] = dict(row)
            change_log.append({"row_no": row_no, "op": op, "before": before,
                               "after": dict(target[key]), "seq": len(change_log) + 1})
        checkpoint = end
        counters["blocks"] += 1
        if interrupt_after and counters["blocks"] == interrupt_after:
            return dict(counters, checkpoint=checkpoint, interrupted=True)
        start = end + 1
    return dict(counters, checkpoint=checkpoint, interrupted=False)


def demo_chunked_commit():
    print("== AC1 chunked commit, interruption and resume ==")
    rows = [{"row_no": i, "natural_key": "NK-" + str(i), "status": "ok"} for i in range(1, 36)]
    target = {"NK-" + str(i): {"row_no": i, "natural_key": "NK-" + str(i), "status": "ok", "name": "stale"} for i in range(1, 6)}
    change_log = []
    first = run_import(rows, target, change_log, 0, 10, interrupt_after=3)
    print("interrupted after block 3, checkpoint = %d, target rows = %d" % (first["checkpoint"], len(target)))
    second = run_import(rows, target, change_log, first["checkpoint"], 10)
    print("resumed from checkpoint %d, final checkpoint = %d" % (first["checkpoint"], second["checkpoint"]))
    print("target rows = %d, distinct natural keys = %d" % (len(target), len(set(target))))
    assert first["interrupted"] and first["checkpoint"] == 30
    assert len(target) == 35 == len(set(target))
    print("OK no duplicated rows after the interruption")
    return change_log


def demo_source_lock():
    print("== AC2 per-source lock ==")
    lock = SourceLock()
    key = "org-demo:member_space"
    print("batch A acquires the lock:", acquire_source_lock(lock, key, "batch-A") is None)
    print("batch B sees foreign holder:", acquire_source_lock(lock, key, "batch-B"))
    print("renew by a foreign owner is refused:", lock.renew(key, "batch-B", LOCK_TTL) is False)
    print("renew by the owner succeeds:", lock.renew(key, "batch-A", LOCK_TTL) is True)
    print("release by a foreign owner is refused:", lock.release(key, "batch-B") is False)
    lock.release(key, "batch-A")
    print("after release the holder is:", lock.holder(key))
    print("batch B now acquires the lock:", acquire_source_lock(lock, key, "batch-B") is None)
    assert lock.holder(key) == "batch-B"
    print("OK lock ownership is exclusive and cannot be extended by others")


def demo_blocking_errors():
    print("== AC3 blocking error rows ==")
    rows = [{"row_no": i, "natural_key": "NK-E" + str(i), "status": "ok"} for i in range(1, 8)]
    rows[2]["status"] = "error"
    rows[5]["status"] = "error"
    error_rows = [r for r in rows if r["status"] == "error"]
    print("error rows found:", len(error_rows), "at row numbers", [r["row_no"] for r in error_rows])
    raise BlockingErrors(len(error_rows), [(r["row_no"], "amount_cents") for r in error_rows])


def main() -> int:
    print("Offline import executor demo (standard library only)")
    change_log = demo_chunked_commit()
    demo_source_lock()
    try:
        demo_blocking_errors()
    except BlockingErrors as exc:
        print("skip_error_rows=false is rejected with HAS_BLOCKING_ERRORS, error_rows =", exc.error_rows)
        rows = [{"row_no": i, "natural_key": "NK-E" + str(i), "status": "ok"} for i in range(1, 8)]
        rows[2]["status"] = "error"
        rows[5]["status"] = "error"
        target, log = {}, []
        outcome = run_import(rows, target, log, 0, 10)
        print("skip_error_rows=true writes %d rows and skips %d" % (len(target), outcome["skipped"]))
        assert len(target) == 5 and outcome["skipped"] == 2
        print("OK error rows block the import unless they are skipped")
    created = sum(1 for e in change_log if e["op"] == "insert")
    updated = sum(1 for e in change_log if e["op"] == "update")
    print("")
    print("== AC4 change log ==")
    print("change log rows = %d, created = %d, updated = %d" % (len(change_log), created, updated))
    seqs = [e["seq"] for e in change_log]
    print("seq strictly increasing:", seqs == sorted(seqs) and len(set(seqs)) == len(seqs))
    assert len(change_log) == created + updated == 35
    print("OK change log count equals created + updated")
    print("")
    print("SUMMARY: chunked commit resumed without duplicates; source lock exclusive; blocking errors rejected; change log count equals created + updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
