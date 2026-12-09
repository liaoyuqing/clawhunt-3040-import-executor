"""AC2: a second batch on the same source is rejected with IMPORT_LOCKED."""

from __future__ import annotations

import pytest

from app.importing.executor import ImportLocked, prepare_commit, run_import
from app.importing.lock import holder, release

from tests.conftest import member_payload


def test_ac2_second_batch_gets_import_locked(db, batch_factory, redis_client, settings):
    payloads_a = [member_payload(i, "A") for i in range(1, 6)]
    payloads_b = [member_payload(i, "B") for i in range(1, 6)]
    batch_a = batch_factory(payloads_a, org_id="org-lock")
    batch_b = batch_factory(payloads_b, org_id="org-lock")
    assert batch_a != batch_b

    # First batch takes the per-source lock.
    with db.session() as session:
        batch = prepare_commit(session, batch_a, False, redis_client, settings)
        assert batch.status == "committing"
        assert holder(redis_client, "org-lock", "member_space") == str(batch_a)

    # Second batch on the same org_id + source_type is rejected.
    with db.session() as session:
        with pytest.raises(ImportLocked) as exc:
            prepare_commit(session, batch_b, False, redis_client, settings)
    assert exc.value.current_holder == str(batch_a)
    assert exc.value.remaining_ttl > 0

    # Releasing the first lease lets the second batch through.
    release(redis_client, "org-lock", "member_space", str(batch_a))
    with db.session() as session:
        batch_b_obj = prepare_commit(session, batch_b, False, redis_client, settings)
        assert batch_b_obj.status == "committing"

    # Release batch B, then run batch A to completion and confirm the lock clears.
    release(redis_client, "org-lock", "member_space", str(batch_b))
    with db.session() as session:
        batch = prepare_commit(session, batch_a, False, redis_client, settings)
        outcome = run_import(session, batch, False, redis_client, settings)
        assert outcome.status == "committed"
    assert holder(redis_client, "org-lock", "member_space") is None
