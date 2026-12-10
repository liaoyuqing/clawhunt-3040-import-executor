"""Chunked import orchestration: the loop that drives a block plan.

The loop is kept dependency-free (typing plus the standard-library-only
policy module) so that the production executor and the offline self-test run
the very same code.  The executor supplies commit_block backed by
PostgreSQL; the offline self-test supplies commit_block backed by a dict.

Contract of commit_block(start, end):
    returns (created, updated, skipped) after durably committing that span,
    or raises.  Any exception other than ProcessCrash is treated as a chunk
    failure: the block is recorded, no later block runs, and the outcome
    reports partially_failed.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, Optional, Tuple

from app.importing.policy import next_checkpoint

STATUS_COMMITTED = "committed"
STATUS_PARTIALLY_FAILED = "partially_failed"

BlockOp = Callable[[int, int], Tuple[int, int, int]]


class ProcessCrash(Exception):
    """Simulated process interruption right after a committed chunk.

    Raised only by the crash_after_blocks test hook; it is a normal exception
    so that the surrounding session scope rolls back cleanly, and it is
    re-raised before any chunk-failure bookkeeping, which is what makes it a
    faithful model of the process disappearing between two chunks.
    """


def drive_import(
    plan: Iterable[Tuple[int, int]],
    commit_block: BlockOp,
    *,
    checkpoint: int = 0,
    crash_after_blocks: int = 0,
    on_progress: Optional[Callable[[int], Any]] = None,
    on_renew: Optional[Callable[[], Any]] = None,
) -> Dict[str, Any]:
    """Run every span of the plan, advancing the checkpoint after each commit.

    After a block commits the checkpoint moves to that block end, then the
    progress callback runs and only then the lease is renewed: progress is
    published before the lock TTL is extended, so a reader never sees a fresh
    TTL with a stale percentage.  crash_after_blocks is checked last.
    """

    state: Dict[str, Any] = {
        "status": STATUS_COMMITTED,
        "checkpoint": int(checkpoint or 0),
        "blocks_committed": 0,
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "crashed_at_block": None,
        "failure_block": None,
    }
    for start, end in plan:
        try:
            created, updated, skipped = commit_block(int(start), int(end))
        except ProcessCrash:
            raise
        except Exception as exc:
            state["status"] = STATUS_PARTIALLY_FAILED
            state["failure_block"] = {
                "block_start": int(start),
                "block_end": int(end),
                "error_type": type(exc).__name__,
                "message": str(exc),
            }
            return state
        state["checkpoint"] = next_checkpoint(state["checkpoint"], int(end))
        state["blocks_committed"] += 1
        state["created"] += int(created or 0)
        state["updated"] += int(updated or 0)
        state["skipped"] += int(skipped or 0)
        if on_progress is not None:
            on_progress(int(end))
        if on_renew is not None:
            on_renew()
        if crash_after_blocks and state["blocks_committed"] == crash_after_blocks:
            state["crashed_at_block"] = state["blocks_committed"]
            raise ProcessCrash(
                "simulated process interruption after block "
                + str(state["blocks_committed"])
                + " (rows "
                + str(start)
                + "-"
                + str(end)
                + ")"
            )
    return state
