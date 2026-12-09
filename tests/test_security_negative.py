"""Security negative controls: deliberately sensitive payloads must be caught.

Each case injects a payload that should be rejected, proving the guards are not
vacuous, and asserts the executor refuses to write it.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.importing.executor import BlockingErrors, FingerprintChanged, prepare_commit, run_import
from app.models import MemberSpaceBusiness

from tests.conftest import member_payload


def test_negative_control_error_row_is_blocking(db, batch_factory, redis_client, settings):
    batch_id = batch_factory([member_payload(i) for i in range(1, 4)], error_rows=(2,))
    with db.session() as session:
        with pytest.raises(BlockingErrors):
            prepare_commit(session, batch_id, False, redis_client, settings)
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(MemberSpaceBusiness)) == 0


def test_negative_control_tampered_fingerprint_is_rejected(db, batch_factory, redis_client, settings):
    from app.models import ImportBatch
    batch_id = batch_factory([member_payload(i) for i in range(1, 4)])
    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        batch.fingerprint = "0" * 64
        session.commit()
    with db.session() as session:
        with pytest.raises(FingerprintChanged):
            prepare_commit(session, batch_id, False, redis_client, settings)
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(MemberSpaceBusiness)) == 0


def test_negative_control_skipped_error_rows_are_not_written(db, batch_factory, redis_client, settings):
    batch_id = batch_factory([member_payload(i) for i in range(1, 5)], error_rows=(2,))
    with db.session() as session:
        batch = prepare_commit(session, batch_id, True, redis_client, settings)
        run_import(session, batch, True, redis_client, settings)
    with db.session() as session:
        keys = set(session.scalars(select(MemberSpaceBusiness.natural_key)))
        assert "NK-2" not in keys
        assert len(keys) == 3
