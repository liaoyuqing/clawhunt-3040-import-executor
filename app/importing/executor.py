"""Formal import executor: chunked commits, checkpoint resume, source lock.

Design notes
-----------
* Every chunk is committed as one PostgreSQL transaction that also bumps
  import_batch.last_committed_row_no.  The checkpoint can therefore never
  claim rows that were not committed, and a crash mid-chunk rolls the whole
  chunk back together with the checkpoint.
* After each commit the Redis progress hash and the source-lock TTL are
  refreshed.  Redis is best-effort bookkeeping; the PostgreSQL checkpoint is
  the source of truth for resume.
* Every business-table write appends one import_change_log row with an op,
  before/after snapshots and a strictly increasing seq taken from a
  PostgreSQL sequence.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import Settings
from app.importing.fingerprint import compute_fingerprint, compute_row_digest, compute_rows_digest
from app.importing.engine import ProcessCrash as ProcessCrash, drive_import
from app.importing.lock import acquire, holder, release, renew, ttl as lock_ttl
from app.importing.policy import (
    classify_error_rows,
    is_skippable,
    next_checkpoint,
    plan_chunks,
)
from app.importing.progress import read as read_progress, write as write_progress
from app.models import ImportBatch, ImportChangeLog, ImportSourceRow, MemberSpaceBusiness

logger = logging.getLogger("import.executor")

STATUS_DRY_RUN_READY = "dry_run_ready"
STATUS_COMMITTING = "committing"
STATUS_COMMITTED = "committed"
STATUS_PARTIALLY_FAILED = "partially_failed"
ROW_OK = "ok"
ROW_ERROR = "error"
LOCK_ACQUIRE_ATTEMPTS = 3
LOCK_UNKNOWN_HOLDER = "unknown"


class BatchNotFound(Exception):
    """Raised when the requested batch id does not exist."""


class ImportNotReady(Exception):
    """Raised when the batch status cannot enter the formal import."""
    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__("batch status is " + status)


class FingerprintChanged(Exception):
    """Raised when the recomputed dry-run fingerprint does not match."""


class BlockingErrors(Exception):
    """Raised when error rows exist and skip_error_rows is false."""
    def __init__(self, error_rows: int, sample: List[Dict[str, Any]]) -> None:
        self.error_rows = error_rows
        self.sample = sample
        super().__init__("batch has blocking error rows")


class ImportLocked(Exception):
    """Raised when another batch holds the source lock."""
    def __init__(self, current_holder: str, remaining_ttl: int) -> None:
        self.current_holder = current_holder
        self.remaining_ttl = remaining_ttl
        super().__init__("another batch is committing for this source")


@dataclass
class BlockResult:
    block_start: int
    block_end: int
    created: int = 0
    updated: int = 0
    skipped: int = 0
    replayed: int = 0


@dataclass
class ImportOutcome:
    batch_id: str
    status: str
    total_rows: int
    processed_rows: int
    created_count: int
    updated_count: int
    skipped_rows: int
    blocks_committed: int
    checkpoint: int
    failure_blocks: List[Dict[str, Any]] = field(default_factory=list)
    progress: Dict[str, Any] = field(default_factory=dict)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def load_batch(session: Session, batch_id) -> ImportBatch:
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        raise BatchNotFound("batch " + str(batch_id) + " not found")
    return batch


def fetch_source_rows(session: Session, batch_id) -> List[ImportSourceRow]:
    stmt = (
        select(ImportSourceRow)
        .where(ImportSourceRow.batch_id == batch_id)
        .order_by(ImportSourceRow.row_no)
    )
    return list(session.scalars(stmt))


def count_error_rows(rows: List[ImportSourceRow]) -> int:
    return classify_error_rows(rows)[0]


def error_sample(rows: List[ImportSourceRow], limit: int = 5) -> List[Dict[str, Any]]:
    sample: List[Dict[str, Any]] = []
    for row in rows:
        if is_skippable(row.row_status, True) and len(sample) < limit:
            sample.append(
                {"row_no": row.row_no, "field": row.error_field, "message": row.error_message}
            )
    return sample


def recompute_fingerprint(batch: ImportBatch, rows: List[ImportSourceRow]) -> str:
    digest = compute_rows_digest([row.payload or {} for row in rows])
    return compute_fingerprint(digest, batch.schema_version, batch.parser_version)


def acquire_source_lock(client, batch: ImportBatch, settings: Settings) -> Optional[str]:
    """Take the per-source lock.

    Returns None when this batch owns the lock.  When the lock is held by
    another batch the foreign holder id is returned, so the caller can raise
    ImportLocked.  The NX attempt can lose a race against a release, so the
    holder is re-read with a bounded retry: the lock is never reported as
    acquired unless this batch really owns it.
    """

    own_id = str(batch.id)
    for _ in range(LOCK_ACQUIRE_ATTEMPTS):
        if acquire(client, batch.org_id, batch.source_type, own_id, settings.lock_ttl_seconds):
            return None
        current = holder(client, batch.org_id, batch.source_type)
        if current is None:
            # The previous holder released between the NX attempt and the read.
            # Retry instead of assuming we own the lock.
            continue
        if current == own_id:
            if renew(client, batch.org_id, batch.source_type, own_id, settings.lock_ttl_seconds):
                return None
            # Someone took the lock over in the meantime: report that holder.
            return holder(client, batch.org_id, batch.source_type) or LOCK_UNKNOWN_HOLDER
        return current
    return holder(client, batch.org_id, batch.source_type) or LOCK_UNKNOWN_HOLDER


def prepare_commit(
    session: Session,
    batch_id,
    skip_error_rows: bool,
    redis_client,
    settings: Settings,
) -> ImportBatch:
    """Take the source lock, validate eligibility and mark the batch committing.

    The lock is taken before any validation so that a batch of the same source
    is rejected with ImportLocked even when it would otherwise fail validation.
    A validation failure releases the lock this call took, so a rejected batch
    never blocks the source.
    """

    batch = load_batch(session, batch_id)
    foreign = acquire_source_lock(redis_client, batch, settings)
    if foreign is not None:
        raise ImportLocked(foreign, lock_ttl(redis_client, batch.org_id, batch.source_type))
    try:
        if batch.status not in (STATUS_DRY_RUN_READY, STATUS_COMMITTING):
            raise ImportNotReady(batch.status)
        rows = fetch_source_rows(session, batch.id)
        expected = recompute_fingerprint(batch, rows)
        if (batch.fingerprint or "") != expected:
            raise FingerprintChanged("recomputed fingerprint does not match the dry run")
        error_rows = count_error_rows(rows)
        if not skip_error_rows and error_rows > 0:
            raise BlockingErrors(error_rows, error_sample(rows))
    except Exception:
        release(redis_client, batch.org_id, batch.source_type, str(batch.id))
        raise
    if batch.status == STATUS_COMMITTING:
        # Resume of an interrupted run for the same batch: keep the checkpoint.
        session.commit()
        return batch
    batch.status = STATUS_COMMITTING
    batch.committed_by = settings.committed_by
    batch.commit_started_at = utcnow()
    session.commit()
    return batch


def _business_values(batch: ImportBatch, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "org_id": batch.org_id,
        "site_id": str(payload.get("site_id", batch.site_id or "")),
        "natural_key": str(payload.get("natural_key", "")),
        "name": str(payload.get("name", "")),
        "category": str(payload.get("category", "")),
        "amount_cents": int(payload.get("amount_cents", 0) or 0),
        "external_ref": payload.get("external_ref"),
    }


def _next_seq(session: Session) -> int:
    return int(session.scalar(select(func.nextval("imp3040.import_change_log_seq"))) or 0)


_SET_COLUMNS = (
    "site_id",
    "name",
    "category",
    "amount_cents",
    "external_ref",
)


def _apply_business_row(
    session: Session,
    batch: ImportBatch,
    row: ImportSourceRow,
    settings: Settings,
    block: BlockResult,
    already_logged: set,
) -> None:
    """Write one business row and its change-log entry.

    The change log is keyed by (batch_id, row_no, row_digest).  A row number
    whose payload digest was already logged under this batch is a replay of a
    committed chunk: nothing is written again.  A row number whose content
    changed is a real new change and gets its own log entry, so the sequence of
    updates on one business row is preserved.
    """

    payload = dict(row.payload or {})
    digest = compute_row_digest(payload)
    if (row.row_no, digest) in already_logged:
        block.replayed += 1
        return
    values = _business_values(batch, payload)
    existing = session.scalar(
        select(MemberSpaceBusiness).where(
            MemberSpaceBusiness.org_id == batch.org_id,
            MemberSpaceBusiness.natural_key == values["natural_key"],
        )
    )
    before: Optional[Dict[str, Any]] = None
    if existing is not None:
        # Same columns as after_snapshot, so two entries for one business row
        # chain: the second entry's before equals the first entry's after.
        before = {
            "org_id": existing.org_id,
            "site_id": existing.site_id,
            "natural_key": existing.natural_key,
            "name": existing.name,
            "category": existing.category,
            "amount_cents": existing.amount_cents,
            "external_ref": existing.external_ref,
        }
    # xmax = 0 is true only for a freshly inserted tuple; a conflicting update
    # leaves xmax at the updating transaction id.  This tells a real insert
    # from an overwrite, so a replayed row is counted as an update, never as a
    # second create.
    stored = session.execute(
        pg_insert(MemberSpaceBusiness)
        .values(**values, created_by=settings.committed_by)
        .on_conflict_do_update(
            index_elements=[MemberSpaceBusiness.org_id, MemberSpaceBusiness.natural_key],
            set_={name: values[name] for name in _SET_COLUMNS},
        )
        .returning(
            MemberSpaceBusiness.id,
            literal_column("xmax = 0").label("inserted"),
        )
    ).one()
    inserted = bool(stored[1])
    op = "insert" if inserted else "update"
    if inserted:
        block.created += 1
    else:
        block.updated += 1
    logged = session.execute(
        pg_insert(ImportChangeLog)
        .values(
            batch_id=batch.id,
            row_no=row.row_no,
            op=op,
            before_snapshot=before,
            after_snapshot=dict(values),
            row_digest=digest,
            seq=_next_seq(session),
        )
        .on_conflict_do_nothing(index_elements=["batch_id", "row_no", "row_digest"])
        .returning(ImportChangeLog.id)
    ).fetchone()
    if logged is None:
        # Second line of defence: the (batch_id, row_no, row_digest) conflict
        # target already held this entry, so the counter bump above is undone.
        if inserted:
            block.created -= 1
        else:
            block.updated -= 1
        block.replayed += 1


def commit_chunk(
    session: Session,
    batch: ImportBatch,
    rows: List[ImportSourceRow],
    skip_error_rows: bool,
    settings: Settings,
    block: BlockResult,
    redis_client=None,
) -> None:
    """Write one chunk and its checkpoint in a single PostgreSQL transaction.

    Rows, change-log entries and the checkpoint commit together; the checkpoint
    stops a replay on the normal path, and the change-log conflict target is
    the idempotency backstop when a crash forces one.

    The source lease is renewed BEFORE this chunk is committed.  The TTL is
    far larger than one chunk, but if the process dies between the commit and
    the post-commit renewal the data would be durable while the lease ran out
    and another batch could take the source.  Renewing first removes that gap:
    a failed renewal means the lease already moved on, so the chunk is not
    committed at all and ImportLocked is raised.
    """

    if redis_client is not None and not renew(
        redis_client,
        batch.org_id,
        batch.source_type,
        str(batch.id),
        settings.lock_ttl_seconds,
    ):
        raise ImportLocked(
            holder(redis_client, batch.org_id, batch.source_type) or LOCK_UNKNOWN_HOLDER,
            lock_ttl(redis_client, batch.org_id, batch.source_type),
        )

    already_logged = set(
        session.execute(
            select(ImportChangeLog.row_no, ImportChangeLog.row_digest).where(
                ImportChangeLog.batch_id == batch.id,
                ImportChangeLog.row_no.in_([row.row_no for row in rows]),
            )
        ).all()
    )
    for row in rows:
        if is_skippable(row.row_status, skip_error_rows):
            block.skipped += 1
            continue
        if row.row_status == ROW_ERROR:
            raise BlockingErrors(1, error_sample([row]))
        _apply_business_row(session, batch, row, settings, block, already_logged)
    session.flush()
    batch.last_committed_row_no = next_checkpoint(batch.last_committed_row_no or 0, block.block_end)
    batch.skipped_rows = (batch.skipped_rows or 0) + block.skipped
    session.commit()


def finalise(
    session: Session,
    batch: ImportBatch,
    settings: Settings,
    status: str,
    failure_blocks: List[Dict[str, Any]],
) -> None:
    batch.status = status
    batch.committed_at = utcnow()
    batch.rollback_deadline = batch.committed_at + timedelta(days=settings.rollback_days)
    batch.failure_blocks = failure_blocks
    session.commit()


def run_import(
    session: Session,
    batch: ImportBatch,
    skip_error_rows: bool,
    redis_client,
    settings: Settings,
    crash_after_blocks: int = 0,
) -> ImportOutcome:
    """Replay the batch in chunks, resuming from the stored checkpoint.

    The ordering itself lives in app.importing.engine.drive_import, so the
    offline self-test drives the same loop against an in-memory store.
    """

    rows = fetch_source_rows(session, batch.id)
    total = len(rows)
    by_no = {row.row_no: row for row in rows}
    checkpoint = min(batch.last_committed_row_no or 0, total)
    spans = plan_chunks(total, checkpoint, settings.chunk_size)

    def commit_block(start: int, end: int):
        block = BlockResult(block_start=start, block_end=end)
        commit_chunk(
            session,
            batch,
            [by_no[n] for n in range(start, end + 1)],
            skip_error_rows,
            settings,
            block,
            redis_client,
        )
        return block.created, block.updated, block.skipped

    result = drive_import(
        spans,
        commit_block,
        checkpoint=checkpoint,
        crash_after_blocks=crash_after_blocks,
        on_progress=lambda end: write_progress(redis_client, str(batch.id), end, total),
        on_renew=lambda: renew(
            redis_client,
            batch.org_id,
            batch.source_type,
            str(batch.id),
            settings.lock_ttl_seconds,
        ),
    )

    if result["status"] == STATUS_PARTIALLY_FAILED:
        failure_blocks = [dict(result["failure_block"])]
        failure_blocks[0]["message"] = failure_blocks[0]["message"][: settings.max_failure_message_len]
        finalise(session, batch, settings, STATUS_PARTIALLY_FAILED, failure_blocks)
        release(redis_client, batch.org_id, batch.source_type, str(batch.id))
        return ImportOutcome(
            batch_id=str(batch.id),
            status=STATUS_PARTIALLY_FAILED,
            total_rows=total,
            processed_rows=result["checkpoint"],
            created_count=result["created"],
            updated_count=result["updated"],
            skipped_rows=result["skipped"],
            blocks_committed=result["blocks_committed"],
            checkpoint=batch.last_committed_row_no or 0,
            failure_blocks=failure_blocks,
            progress=read_progress(redis_client, str(batch.id)),
        )

    finalise(session, batch, settings, STATUS_COMMITTED, [])
    release(redis_client, batch.org_id, batch.source_type, str(batch.id))
    return ImportOutcome(
        batch_id=str(batch.id),
        status=STATUS_COMMITTED,
        total_rows=total,
        processed_rows=total,
        created_count=result["created"],
        updated_count=result["updated"],
        skipped_rows=result["skipped"],
        blocks_committed=result["blocks_committed"],
        checkpoint=batch.last_committed_row_no or 0,
        failure_blocks=[],
        progress=read_progress(redis_client, str(batch.id)),
    )
