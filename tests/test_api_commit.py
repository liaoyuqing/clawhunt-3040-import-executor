"""API contract: commit endpoint returns the documented error codes."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import ImportBatch

from tests.conftest import member_payload


def _client(settings) -> TestClient:
    return TestClient(create_app(settings))


def test_api_commit_happy_path_and_lock(db, batch_factory, redis_client, settings):
    client = _client(settings)
    payloads_a = [member_payload(i, "API") for i in range(1, 6)]
    payloads_b = [member_payload(i, "APIB") for i in range(1, 6)]
    batch_a = batch_factory(payloads_a, org_id="org-api")
    batch_b = batch_factory(payloads_b, org_id="org-api")

    resp = client.post("/api/v1/import/batches/" + str(batch_a) + "/commit", json={})
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["batch_id"] == str(batch_a)
    assert body["task_id"]

    # Lock is still held because no worker consumed the job.
    resp_locked = client.post("/api/v1/import/batches/" + str(batch_b) + "/commit", json={})
    assert resp_locked.status_code == 409, resp_locked.text
    assert resp_locked.json()["detail"]["code"] == "IMPORT_LOCKED"
    assert resp_locked.json()["detail"]["holder"] == str(batch_a)


def test_api_batch_not_found(redis_client, settings):
    client = _client(settings)
    resp = client.post("/api/v1/import/batches/" + str(uuid.uuid4()) + "/commit", json={})
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "BATCH_NOT_FOUND"


def test_api_not_ready(db, batch_factory, redis_client, settings):
    client = _client(settings)
    batch_id = batch_factory([member_payload(i) for i in range(1, 3)], status="dry_run")
    resp = client.post("/api/v1/import/batches/" + str(batch_id) + "/commit", json={})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "IMPORT_NOT_READY"


def test_api_fingerprint_changed(db, batch_factory, redis_client, settings):
    client = _client(settings)
    batch_id = batch_factory([member_payload(i) for i in range(1, 3)])
    with db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        batch.fingerprint = "deadbeef" + "0" * 56
        session.commit()
    resp = client.post("/api/v1/import/batches/" + str(batch_id) + "/commit", json={})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "IMPORT_FINGERPRINT_CHANGED"


def test_api_has_blocking_errors(db, batch_factory, redis_client, settings):
    client = _client(settings)
    batch_id = batch_factory([member_payload(i) for i in range(1, 6)], error_rows=(2,))
    resp = client.post("/api/v1/import/batches/" + str(batch_id) + "/commit", json={})
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["code"] == "HAS_BLOCKING_ERRORS"
    assert detail["error_rows"] == 1
    assert detail["sample"][0]["row_no"] == 2
