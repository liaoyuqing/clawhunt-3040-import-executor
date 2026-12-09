"""AC1: force a crash after the 3rd chunk commit, resume from the checkpoint."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.config import Settings
from app.db import Database
from app.importing.executor import (
    BlockResult,
    ProcessCrash,
    commit_chunk,
    fetch_source_rows,
    prepare_commit,
    run_import,
)
from app.importing.lock import holder
from app.importing.progress import read as read_progress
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


def test_ac1_checkpoint_resume_without_duplicates(db, batch_factory, redis_client, settings):
    chunk_settings = _chunk_settings(settings)
    payloads = [member_payload(i) for i in range(1, 36)]  # 35 rows -> 4 chunks
    batch_id = batch_factory(payloads)

    # Phase 1: mark the batch committing, then interrupt the process after 3 chunks.
    with db.session() as session:
        batch = prepare_commit(session, batch_id, False, redis_client, chunk_settings)
        with pytest.raises(ProcessCrash):
            run_import(session, batch, False, redis_client, chunk_settings, crash_after_blocks=3)

    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        assert batch.last_committed_row_no == 30
        assert batch.status == "committing"
        committed = session.scalar(
            select(func.count()).select_from(MemberSpaceBusiness).where(
                MemberSpaceBusiness.org_id == batch.org_id,
            )
        )
        assert committed == 30
    assert holder(redis_client, "org-fixture", "member_space") == str(batch_id)

    progress = read_progress(redis_client, str(batch_id))
    assert progress["processed"] == 30
    assert progress["total"] == 35
    assert progress["percent"] == 85.71

    # Phase 2: restart, re-enter the lock and finish from the checkpoint.
    with db.session() as session:
        batch = prepare_commit(session, batch_id, False, redis_client, chunk_settings)
        outcome = run_import(session, batch, False, redis_client, chunk_settings)
        assert outcome.status == "committed"
        assert outcome.checkpoint == 35
        assert outcome.created_count == 5

    with db.session() as session:
        total_rows = session.scalar(
            select(func.count()).select_from(MemberSpaceBusiness).where(
                MemberSpaceBusiness.org_id == "org-fixture",
            )
        )
        distinct_keys = session.scalar(
            select(func.count(func.distinct(MemberSpaceBusiness.natural_key))).where(
                MemberSpaceBusiness.org_id == "org-fixture",
            )
        )
        assert total_rows == 35
        assert distinct_keys == 35


def test_checkpoint_change_log_and_rows_commit_atomically(
    db, batch_factory, redis_client, settings
):
    """The chunk rows, its change log and the checkpoint share one transaction."""

    chunk_settings = _chunk_settings(settings)
    payloads = [member_payload(i) for i in range(1, 11)]
    batch_id = batch_factory(payloads)

    with db.session() as session:
        prepare_commit(session, batch_id, False, redis_client, chunk_settings)

    # Freeze the commit inside commit_chunk so the in-flight transaction can be
    # inspected from a second connection before it becomes visible.
    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        rows = fetch_source_rows(session, batch.id)
        block = BlockResult(block_start=1, block_end=10)
        real_commit = session.commit
        session.commit = lambda: None
        try:
            commit_chunk(session, batch, rows, False, chunk_settings, block)
            session.flush()
            # Nothing of the open chunk may be visible to another connection.
            with db.session() as probe:
                assert probe.scalar(
                    select(func.count()).select_from(MemberSpaceBusiness)
                ) == 0
                assert probe.scalar(
                    select(func.count()).select_from(ImportChangeLog)
                ) == 0
                assert probe.get(ImportBatch, batch_id).last_committed_row_no == 0
        finally:
            session.commit = real_commit
            session.commit()

    # After the commit all three become visible together; no partial state.
    with db.session() as session:
        assert session.scalar(
            select(func.count()).select_from(MemberSpaceBusiness)
        ) == 10
        assert session.scalar(
            select(func.count()).select_from(ImportChangeLog)
        ) == 10
        assert session.get(ImportBatch, batch_id).last_committed_row_no == 10
