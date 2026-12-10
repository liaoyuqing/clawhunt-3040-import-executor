"""Shared fixtures: real PostgreSQL 16 + real Redis, no fakes."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import redis as redis_lib
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.importing.fingerprint import compute_fingerprint, compute_rows_digest  # noqa: E402
from app.importing.lock import LOCK_PREFIX  # noqa: E402
from app.importing.progress import PROGRESS_PREFIX  # noqa: E402
from app.models import ImportBatch, ImportSourceRow  # noqa: E402

TABLES = (
    "import_change_log",
    "import_external_ref",
    "import_source_rows",
    "member_space_business",
    "import_batch",
)


def member_payload(index: int, prefix: str = "NK") -> dict:
    return {
        "natural_key": prefix + "-" + str(index),
        "name": "Member " + str(index),
        "site_id": "site-fixture",
        "category": "standard",
        "amount_cents": index * 100,
        "external_ref": "EXT-" + str(index),
    }


@pytest.fixture(scope="session")
def settings():
    return get_settings()


@pytest.fixture(scope="session")
def db(settings):
    database = Database(settings.database_url, settings.schema)
    database.ensure_schema()
    yield database
    database.dispose()


@pytest.fixture(autouse=True)
def clean_tables(request):
    # Tests marked "offline" run against in-memory structures only; they must
    # not open a database connection, so the marker short-circuits before the
    # db fixture is even requested.
    if request.node.get_closest_marker("offline") is not None:
        yield
        return
    db = request.getfixturevalue("db")
    settings = request.getfixturevalue("settings")
    with db.engine.begin() as conn:
        for table in TABLES:
            conn.execute(text("TRUNCATE TABLE " + settings.schema + "." + table + " RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture()
def redis_client(settings):
    client = redis_lib.Redis.from_url(settings.redis_url, decode_responses=True)
    yield client
    for key in client.keys(LOCK_PREFIX + "*"):
        client.delete(key)
    for key in client.keys(PROGRESS_PREFIX + "*"):
        client.delete(key)
    client.close()


@pytest.fixture()
def batch_factory(db):
    def _make(
        payloads,
        *,
        status="dry_run_ready",
        org_id="org-fixture",
        source_type="member_space",
        site_id="site-fixture",
        schema_version="v1",
        parser_version="v1",
        error_rows=(),
    ):
        with db.session() as session:
            batch = ImportBatch(
                org_id=org_id,
                site_id=site_id,
                source_type=source_type,
                status=status,
                schema_version=schema_version,
                parser_version=parser_version,
                total_rows=len(payloads),
                error_rows=len(error_rows),
                failure_blocks=[],
            )
            session.add(batch)
            session.flush()
            for row_no, payload in enumerate(payloads, start=1):
                is_error = row_no in error_rows
                session.add(
                    ImportSourceRow(
                        batch_id=batch.id,
                        row_no=row_no,
                        payload=payload,
                        row_status="error" if is_error else "ok",
                        error_field="amount_cents" if is_error else None,
                        error_message="amount_cents is not a valid integer" if is_error else None,
                    )
                )
            digest = compute_rows_digest(payloads)
            batch.rows_digest = digest
            batch.fingerprint = compute_fingerprint(digest, schema_version, parser_version)
            session.commit()
            return batch.id
    return _make
