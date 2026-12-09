"""AC3: error rows with skip_error_rows=false are rejected."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.importing.executor import BlockingErrors, prepare_commit, run_import
from app.models import ImportBatch, MemberSpaceBusiness

from tests.conftest import member_payload


def test_ac3_blocking_error_rows(db, batch_factory, redis_client, settings):
    payloads = [member_payload(i) for i in range(1, 8)]
    batch_id = batch_factory(payloads, error_rows=(3, 6))

    # skip_error_rows=false -> rejected with HAS_BLOCKING_ERRORS semantics.
    with db.session() as session:
        with pytest.raises(BlockingErrors) as exc:
            prepare_commit(session, batch_id, False, redis_client, settings)
    assert exc.value.error_rows == 2
    assert [row["row_no"] for row in exc.value.sample] == [3, 6]

    # The batch is untouched and still eligible.
    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        assert batch.status == "dry_run_ready"

    # skip_error_rows=true -> error rows skipped, the rest is written.
    with db.session() as session:
        batch = prepare_commit(session, batch_id, True, redis_client, settings)
        outcome = run_import(session, batch, True, redis_client, settings)
        assert outcome.status == "committed"
        assert outcome.skipped_rows == 2
        assert outcome.created_count == 5

    with db.session() as session:
        written = session.scalar(
            select(func.count()).select_from(MemberSpaceBusiness).where(
                MemberSpaceBusiness.org_id == "org-fixture",
            )
        )
        assert written == 5
