"""AC1 backstop: replaying an already committed chunk stays idempotent.

The checkpoint keeps the normal path from replaying a chunk.  This test
rewinds the checkpoint behind a committed chunk on purpose, then runs the
executor again: the business table, the change log and the AC4 identity
created + updated == change-log rows must all be unaffected.
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.config import Settings
from app.importing.executor import prepare_commit, run_import
from app.importing.lock import acquire
from app.models import ImportBatch, ImportChangeLog, MemberSpaceBusiness

from tests.conftest import member_payload


def _chunk_settings(settings) -> Settings:
    return Settings(
        database_url=settings.database_url,
        redis_url=settings.redis_url,
        schema=settings.schema,
        chunk_size=10,
        lock_ttl_seconds=settings.lock_ttl_seconds,
        rollback_days=settings.rollback_days,
        max_failure_message_len=settings.max_failure_message_len,
        committed_by=settings.committed_by,
    )


def _counts(db, batch_id):
    with db.session() as session:
        rows = session.scalar(
            select(func.count()).select_from(MemberSpaceBusiness).where(
                MemberSpaceBusiness.org_id == "org-fixture",
            )
        )
        logged = session.scalar(
            select(func.count()).select_from(ImportChangeLog).where(
                ImportChangeLog.batch_id == batch_id,
            )
        )
        batch = session.get(ImportBatch, batch_id)
        return rows, logged, batch.last_committed_row_no


def test_replayed_chunk_writes_nothing_again(db, batch_factory, redis_client, settings):
    chunk_settings = _chunk_settings(settings)
    payloads = [member_payload(i) for i in range(1, 36)]  # 35 rows -> 4 chunks
    batch_id = batch_factory(payloads)

    with db.session() as session:
        batch = prepare_commit(session, batch_id, False, redis_client, chunk_settings)
        first = run_import(session, batch, False, redis_client, chunk_settings)
    assert first.status == "committed"
    assert first.created_count == 35 and first.updated_count == 0

    rows_before, logged_before, checkpoint_before = _counts(db, batch_id)
    assert (rows_before, logged_before, checkpoint_before) == (35, 35, 35)
    assert first.created_count + first.updated_count == logged_before

    # Rewind the checkpoint behind an already committed chunk, as a crash just
    # before the checkpoint write would have left it.
    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        batch.status = "committing"
        batch.last_committed_row_no = 10
        session.commit()
        # The recovering worker takes the source lease back before it replays.
        acquire(
            redis_client,
            batch.org_id,
            batch.source_type,
            str(batch.id),
            chunk_settings.lock_ttl_seconds,
        )

    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        replay = run_import(session, batch, False, redis_client, chunk_settings)

    assert replay.status == "committed"
    assert replay.checkpoint == 35
    assert replay.created_count == 0 and replay.updated_count == 0

    rows_after, logged_after, checkpoint_after = _counts(db, batch_id)
    assert rows_after == rows_before
    assert logged_after == logged_before
    assert checkpoint_after == 35
    assert replay.created_count + replay.updated_count == logged_after - logged_before
    assert first.created_count + first.updated_count == logged_after


def test_change_log_seq_strictly_increases(db, batch_factory, redis_client, settings):
    chunk_settings = _chunk_settings(settings)
    batch_id = batch_factory([member_payload(i) for i in range(1, 13)])
    with db.session() as session:
        batch = prepare_commit(session, batch_id, False, redis_client, chunk_settings)
        run_import(session, batch, False, redis_client, chunk_settings)
    with db.session() as session:
        seqs = list(
            session.scalars(
                select(ImportChangeLog.seq)
                .where(ImportChangeLog.batch_id == batch_id)
                .order_by(ImportChangeLog.seq)
            )
        )
    assert len(seqs) == 12
    assert all(seqs[i] < seqs[i + 1] for i in range(len(seqs) - 1))