"""AC4: import_change_log count equals created_count + updated_count."""

from __future__ import annotations

from sqlalchemy import func, select

from app.importing.executor import prepare_commit, run_import
from app.models import ImportChangeLog, MemberSpaceBusiness

from tests.conftest import member_payload


def test_ac4_change_log_matches_write_counts(db, batch_factory, redis_client, settings):
    payloads = [member_payload(i) for i in range(1, 13)]
    batch_id = batch_factory(payloads)

    # Pre-seed rows 1..5 so they become updates, rows 6..12 are inserts.
    with db.session() as session:
        for i in range(1, 6):
            session.add(
                MemberSpaceBusiness(
                    org_id="org-fixture",
                    site_id="site-fixture",
                    natural_key="NK-" + str(i),
                    name="stale " + str(i),
                    category="legacy",
                    amount_cents=1,
                    external_ref="STALE-" + str(i),
                )
            )
        session.commit()

    with db.session() as session:
        batch = prepare_commit(session, batch_id, False, redis_client, settings)
        outcome = run_import(session, batch, False, redis_client, settings)
        assert outcome.status == "committed"
        assert outcome.created_count == 7
        assert outcome.updated_count == 5

    with db.session() as session:
        log_rows = session.scalar(
            select(func.count()).select_from(ImportChangeLog).where(
                ImportChangeLog.batch_id == batch_id,
            )
        )
        insert_rows = session.scalar(
            select(func.count()).select_from(ImportChangeLog).where(
                ImportChangeLog.batch_id == batch_id,
                ImportChangeLog.op == "insert",
            )
        )
        update_rows = session.scalar(
            select(func.count()).select_from(ImportChangeLog).where(
                ImportChangeLog.batch_id == batch_id,
                ImportChangeLog.op == "update",
            )
        )
        seqs = list(
            session.scalars(
                select(ImportChangeLog.seq)
                .where(ImportChangeLog.batch_id == batch_id)
                .order_by(ImportChangeLog.seq),
            )
        )

        assert log_rows == outcome.created_count + outcome.updated_count
        assert log_rows == 12
        assert insert_rows == outcome.created_count
        assert update_rows == outcome.updated_count
        assert seqs == sorted(seqs)
        assert len(set(seqs)) == len(seqs)
