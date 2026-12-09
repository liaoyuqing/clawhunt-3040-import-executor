"""Lock ordering and ownership correctness for the per-source lock.

Covers the two properties the executor must guarantee:
* the lock is taken before validation, so a competing batch of the same source
  is rejected with ImportLocked even when it carries error rows;
* a rejected batch releases the lock it took, so the source is not blocked;
* renew only extends a lock this batch still owns.
"""
from __future__ import annotations

import pytest

from app.importing.executor import (
    BlockingErrors,
    ImportLocked,
    acquire_source_lock,
    prepare_commit,
)
from app.importing.lock import acquire, holder, release, renew, ttl

from tests.conftest import member_payload


def test_lock_is_taken_before_error_row_check(db, batch_factory, redis_client, settings):
    # Batch A holds the lock for this org_id + source_type.
    batch_a = batch_factory(
        [member_payload(i, "A") for i in range(1, 4)], org_id="org-order"
    )
    with db.session() as session:
        prepare_commit(session, batch_a, False, redis_client, settings)
    assert holder(redis_client, "org-order", "member_space") == str(batch_a)

    # Batch B has error rows and would fail validation on its own.  Because the
    # lock is checked first, B is rejected with ImportLocked, not BlockingErrors.
    batch_b = batch_factory(
        [member_payload(i, "B") for i in range(1, 4)],
        org_id="org-order",
        error_rows=(2,),
    )
    with db.session() as session:
        with pytest.raises(ImportLocked) as exc:
            prepare_commit(session, batch_b, False, redis_client, settings)
    assert exc.value.current_holder == str(batch_a)

    # B never wrote anything and did not take the lock over.
    assert holder(redis_client, "org-order", "member_space") == str(batch_a)


def test_rejected_batch_releases_the_lock_it_took(db, batch_factory, redis_client, settings):
    # Batch C takes the lock and is then rejected because of its error rows.
    batch_c = batch_factory(
        [member_payload(i, "C") for i in range(1, 4)],
        org_id="org-release",
        error_rows=(2,),
    )
    with db.session() as session:
        with pytest.raises(BlockingErrors):
            prepare_commit(session, batch_c, False, redis_client, settings)

    # The lock was released, so the next batch of the same source can take it.
    assert holder(redis_client, "org-release", "member_space") is None
    batch_d = batch_factory(
        [member_payload(i, "D") for i in range(1, 4)], org_id="org-release"
    )
    with db.session() as session:
        prepare_commit(session, batch_d, False, redis_client, settings)
    assert holder(redis_client, "org-release", "member_space") == str(batch_d)


def test_renew_only_extends_a_lock_this_batch_owns(db, batch_factory, redis_client, settings):
    batch_a = batch_factory(
        [member_payload(i, "A") for i in range(1, 4)], org_id="org-renew"
    )
    with db.session() as session:
        prepare_commit(session, batch_a, False, redis_client, settings)

    ttl_before = ttl(redis_client, "org-renew", "member_space")
    # A different batch id must not extend the lock.
    assert renew(redis_client, "org-renew", "member_space", "some-other-batch", 1800) is False
    assert ttl(redis_client, "org-renew", "member_space") <= ttl_before
    # The real owner can extend it.
    assert renew(redis_client, "org-renew", "member_space", str(batch_a), 1800) is True
    assert holder(redis_client, "org-renew", "member_space") == str(batch_a)


def test_acquire_source_lock_retries_when_holder_disappears(db, batch_factory, redis_client, settings):
    batch_a = batch_factory(
        [member_payload(i, "A") for i in range(1, 4)], org_id="org-retry"
    )
    # Another batch holds the lock: the foreign holder is reported.
    with db.session() as session:
        prepare_commit(session, batch_a, False, redis_client, settings)
    batch_b = batch_factory(
        [member_payload(i, "B") for i in range(1, 4)], org_id="org-retry"
    )
    with db.session() as session:
        from app.models import ImportBatch

        competitor = session.get(ImportBatch, batch_b)
        foreign = acquire_source_lock(redis_client, competitor, settings)
    assert foreign == str(batch_a)

    # After the holder releases, the next attempt really takes the lock.
    release(redis_client, "org-retry", "member_space", str(batch_a))
    with db.session() as session:
        from app.models import ImportBatch

        target = session.get(ImportBatch, batch_b)
        assert acquire_source_lock(redis_client, target, settings) is None
    assert holder(redis_client, "org-retry", "member_space") == str(batch_b)
