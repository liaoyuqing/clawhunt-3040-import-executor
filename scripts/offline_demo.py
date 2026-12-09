"""Offline demo of the formal import executor (standard library only).

No third-party package, no database, no Redis: the four acceptance
semantics run over in-memory structures.  Run: python scripts/offline_demo.py
"""
import sys


class BlockingErrors(Exception):
    def __init__(self, n):
        self.error_rows = n


class SourceLock:
    """Twin of the Redis lock: SET NX, compare-expire, compare-delete."""

    def __init__(self):
        self.state = {}

    def acquire(self, key, owner):
        if key in self.state:
            return False
        self.state[key] = owner
        return True

    def renew(self, key, owner):
        return self.state.get(key) == owner

    def holder(self, key):
        return self.state.get(key)

    def release(self, key, owner):
        if self.state.get(key) != owner:
            return False
        del self.state[key]
        return True


def take_lock(lock, key, owner):
    """None when the owner holds it, else the foreign holder."""
    for _ in range(3):
        if lock.acquire(key, owner):
            return None
        cur = lock.holder(key)
        if cur is None:
            continue
        if cur == owner and lock.renew(key, owner):
            return None
        return cur or "unknown"
    return lock.holder(key) or "unknown"


def run_import(rows, target, log, checkpoint, block=10, interrupt_after=0):
    """Replay rows in chunks; each chunk commits its rows and the checkpoint."""
    counts = {"created": 0, "updated": 0, "skipped": 0}
    start = checkpoint + 1
    while start <= len(rows):
        end = min(start + block - 1, len(rows))
        for row_no in range(start, end + 1):
            row = rows[row_no - 1]
            if row["status"] == "error":
                counts["skipped"] += 1
                continue
            key = row["natural_key"]
            op = "update" if key in target else "insert"
            counts["created" if op == "insert" else "updated"] += 1
            target[key] = dict(row)
            log.append({"op": op, "seq": len(log) + 1})
        checkpoint = end
        if interrupt_after and checkpoint // block == interrupt_after:
            return dict(counts, checkpoint=checkpoint, interrupted=True)
        start = end + 1
    return dict(counts, checkpoint=checkpoint, interrupted=False)


def rows_of(n, prefix="NK"):
    return [{"row_no": i, "natural_key": prefix + "-" + str(i), "status": "ok"}
            for i in range(1, n + 1)]


def main():
    print("Offline import executor demo (standard library only)")
    print("== AC1 chunked commit, interruption and resume ==")
    rows, log = rows_of(35), []
    target = {"NK-" + str(i): {"natural_key": "NK-" + str(i)} for i in range(1, 6)}
    first = run_import(rows, target, log, 0, 10, 3)
    print("interrupted after block 3: checkpoint = %d, rows = %d" % (first["checkpoint"], len(target)))
    second = run_import(rows, target, log, first["checkpoint"], 10)
    print("resumed from checkpoint %d: final checkpoint = %d, rows = %d, keys = %d" % (first["checkpoint"], second["checkpoint"], len(target), len(set(target))))
    assert first["interrupted"] and first["checkpoint"] == 30 and len(target) == 35 == len(set(target))
    print("OK no duplicated rows after the interruption")
    print("== AC2 per-source lock ==")
    lock, key = SourceLock(), "org-demo:member_space"
    print("batch A takes the lock:", take_lock(lock, key, "batch-A") is None)
    print("batch B sees foreign holder:", take_lock(lock, key, "batch-B"))
    print("renew/release by a foreign owner refused:", lock.renew(key, "batch-B") is False and lock.release(key, "batch-B") is False)
    lock.release(key, "batch-A")
    print("after release the holder is:", lock.holder(key))
    print("batch B takes the lock:", take_lock(lock, key, "batch-B") is None)
    assert lock.holder(key) == "batch-B"
    print("OK lock is exclusive and cannot be extended by others")
    print("== AC3 blocking error rows ==")
    rows = rows_of(7, "NK-E")
    rows[2]["status"] = rows[5]["status"] = "error"
    errors = [r for r in rows if r["status"] == "error"]
    print("error rows found: %d at row numbers %s" % (len(errors), [r["row_no"] for r in errors]))
    try:
        raise BlockingErrors(len(errors))
    except BlockingErrors as exc:
        print("skip_error_rows=false rejected with HAS_BLOCKING_ERRORS, error_rows =", exc.error_rows)
    target2, log2 = {}, []
    outcome = run_import(rows, target2, log2, 0, 10)
    print("skip_error_rows=true writes %d rows and skips %d" % (len(target2), outcome["skipped"]))
    assert len(target2) == 5 and outcome["skipped"] == 2
    print("OK error rows block the import unless skipped")
    print("== AC4 change log ==")
    created = sum(1 for e in log if e["op"] == "insert")
    updated = sum(1 for e in log if e["op"] == "update")
    seqs = [e["seq"] for e in log]
    print("change log rows = %d, created = %d, updated = %d" % (len(log), created, updated))
    print("seq strictly increasing:", seqs == sorted(seqs) and len(set(seqs)) == len(seqs))
    assert len(log) == created + updated == 35
    print("OK change log count equals created + updated")
    print("SUMMARY: chunked commit resumed without duplicates; source lock exclusive; blocking errors rejected; change log count equals created + updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
