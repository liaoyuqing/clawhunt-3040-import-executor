"""AC4: the change log records every real change of one row, in sequence.

The write path keys a change-log entry by (batch_id, row_no, row_digest).  A
row number whose payload is unchanged is a replay and must not append; a row
number whose payload changed is a new change and must append, chaining the
second entry's before_snapshot to the first entry's after_snapshot.
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.importing.executor import prepare_commit, run_import
from app.importing.lock import acquire
from app.models import ImportBatch, ImportChangeLog, ImportSourceRow

from tests.conftest import member_payload


def _hold_lease(redis_client, batch, settings) -> None:
    """A worker that resumes a batch owns the source lease again.

    run_import releases the lease when it finishes, so a replay driven by the
    test has to take it back first, exactly like prepare_commit would for a
    recovered batch.
    """

    acquire(
        redis_client,
        batch.org_id,
        batch.source_type,
        str(batch.id),
        settings.lock_ttl_seconds,
    )


def _log_rows(db, batch_id):
    with db.session() as session:
        return list(
            session.scalars(
                select(ImportChangeLog)
                .where(ImportChangeLog.batch_id == batch_id)
                .order_by(ImportChangeLog.seq)
            )
        )


def test_same_row_two_different_payloads_append_two_chained_entries(
    db, batch_factory, redis_client, settings
):
    batch_id = batch_factory([member_payload(1)])

    with db.session() as session:
        batch = prepare_commit(session, batch_id, False, redis_client, settings)
        first = run_import(session, batch, False, redis_client, settings)
    assert first.status == "committed"
    assert (first.created_count, first.updated_count) == (1, 0)

    rows = _log_rows(db, batch_id)
    assert len(rows) == 1
    first_entry = rows[0]
    assert first_entry.op == "insert"
    assert first_entry.before_snapshot is None

    # A real second change of the same source row: new payload, same row_no.
    changed = member_payload(1)
    changed["name"] = "Member 1 renamed"
    changed["amount_cents"] = 999
    with db.session() as session:
        source = session.scalar(
            select(ImportSourceRow).where(
                ImportSourceRow.batch_id == batch_id,
                ImportSourceRow.row_no == 1,
            )
        )
        source.payload = changed
        batch = session.get(ImportBatch, batch_id)
        batch.status = "committing"
        batch.last_committed_row_no = 0
        session.commit()
        _hold_lease(redis_client, batch, settings)

    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        second = run_import(session, batch, False, redis_client, settings)
    assert second.status == "committed"
    assert (second.created_count, second.updated_count) == (0, 1)

    rows = _log_rows(db, batch_id)
    assert len(rows) == 2, "a real second change must append a second entry"
    assert [r.op for r in rows] == ["insert", "update"]
    assert rows[1].before_snapshot == rows[0].after_snapshot
    assert rows[1].after_snapshot["name"] == "Member 1 renamed"
    assert rows[1].after_snapshot["amount_cents"] == 999
    assert len({r.seq for r in rows}) == 2


def test_replaying_the_same_chunk_appends_nothing(db, batch_factory, redis_client, settings):
    payloads = [member_payload(i) for i in range(1, 13)]
    batch_id = batch_factory(payloads)

    with db.session() as session:
        batch = prepare_commit(session, batch_id, False, redis_client, settings)
        first = run_import(session, batch, False, redis_client, settings)
    assert first.status == "committed"
    assert first.created_count == 12 and first.updated_count == 0

    with db.session() as session:
        logged = session.scalar(
            select(func.count()).select_from(ImportChangeLog).where(
                ImportChangeLog.batch_id == batch_id,
            )
        )
    assert logged == 12

    # Rewind the checkpoint to zero: every row is replayed with the same payload.
    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        batch.status = "committing"
        batch.last_committed_row_no = 0
        session.commit()
        _hold_lease(redis_client, batch, settings)

    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        replay = run_import(session, batch, False, redis_client, settings)
    assert replay.status == "committed"
    assert replay.created_count == 0 and replay.updated_count == 0

    with db.session() as session:
        logged_after = session.scalar(
            select(func.count()).select_from(ImportChangeLog).where(
                ImportChangeLog.batch_id == batch_id,
            )
        )
    assert logged_after == 12, "an identical replay must not append entries"
    assert replay.created_count + replay.updated_count == logged_after - logged