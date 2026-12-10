"""ORM models for the import executor.

All tables live in the imp3040 schema.  Business tables follow the shared
convention id (UUID) / org_id / site_id / created_at / created_by / updated_at /
deleted_at (soft delete).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.db import Base

SCHEMA = "imp3040"


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ImportBatch(Base):
    """A dry-run batch that may be promoted to a formal import."""

    __tablename__ = "import_batch"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Uuid, primary_key=True, default=_uuid)
    org_id = Column(String(64), nullable=False, index=True)
    site_id = Column(String(64), nullable=False, default="")
    source_type = Column(String(64), nullable=False, index=True)
    status = Column(String(32), nullable=False, index=True, default="dry_run")
    rows_digest = Column(String(64), nullable=True)
    schema_version = Column(String(32), nullable=False, default="v1")
    parser_version = Column(String(32), nullable=False, default="v1")
    fingerprint = Column(String(64), nullable=True)
    total_rows = Column(Integer, nullable=False, default=0)
    error_rows = Column(Integer, nullable=False, default=0)
    skipped_rows = Column(Integer, nullable=False, default=0)
    last_committed_row_no = Column(Integer, nullable=False, default=0)
    committed_by = Column(String(64), nullable=True)
    commit_started_at = Column(DateTime(timezone=True), nullable=True)
    committed_at = Column(DateTime(timezone=True), nullable=True)
    rollback_deadline = Column(DateTime(timezone=True), nullable=True)
    failure_blocks = Column(JSONB, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    created_by = Column(String(64), nullable=False, default="dry-run")
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    deleted_at = Column(DateTime(timezone=True), nullable=True)


class ImportSourceRow(Base):
    """Rows materialised by the dry run and replayed by the formal import."""

    __tablename__ = "import_source_rows"
    __table_args__ = (
        UniqueConstraint("batch_id", "row_no", name="uq_source_row_batch_no"),
        {"schema": SCHEMA},
    )

    id = Column(Uuid, primary_key=True, default=_uuid)
    batch_id = Column(Uuid, nullable=False, index=True)
    row_no = Column(Integer, nullable=False)
    payload = Column(JSONB, nullable=False, default=dict)
    row_status = Column(String(16), nullable=False, default="ok")
    error_field = Column(String(128), nullable=True)
    error_message = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)


class ImportExternalRef(Base):
    """Natural-key registry that defines the business-table conflict target."""

    __tablename__ = "import_external_ref"
    __table_args__ = (
        UniqueConstraint("org_id", "source_type", "natural_key", name="uq_external_ref_key"),
        {"schema": SCHEMA},
    )

    id = Column(Uuid, primary_key=True, default=_uuid)
    org_id = Column(String(64), nullable=False, index=True)
    source_type = Column(String(64), nullable=False)
    natural_key = Column(String(255), nullable=False)
    external_id = Column(String(128), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)


class ImportChangeLog(Base):
    """Append-only change log used to replay/roll back a committed import."""

    __tablename__ = "import_change_log"
    __table_args__ = (
        UniqueConstraint("batch_id", "row_no", "row_digest", name="uq_change_log_batch_row_digest"),
        Index("ix_change_log_batch_seq", "batch_id", "seq"),
        Index("ix_change_log_batch_row", "batch_id", "row_no"),
        {"schema": SCHEMA},
    )

    id = Column(Uuid, primary_key=True, default=_uuid)
    batch_id = Column(Uuid, nullable=False, index=True)
    row_no = Column(Integer, nullable=False)
    op = Column(String(16), nullable=False)
    before_snapshot = Column(JSONB, nullable=True)
    after_snapshot = Column(JSONB, nullable=True)
    row_digest = Column(String(64), nullable=True)
    seq = Column(BigInteger, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)


class MemberSpaceBusiness(Base):
    """Example business table written by the formal import (fictional data)."""

    __tablename__ = "member_space_business"
    __table_args__ = (
        UniqueConstraint("org_id", "natural_key", name="uq_business_org_natural_key"),
        Index("ix_business_org_key", "org_id", "natural_key"),
        {"schema": SCHEMA},
    )

    id = Column(Uuid, primary_key=True, default=_uuid)
    org_id = Column(String(64), nullable=False, index=True)
    site_id = Column(String(64), nullable=False, default="")
    natural_key = Column(String(255), nullable=False)
    name = Column(String(255), nullable=False, default="")
    category = Column(String(64), nullable=False, default="")
    amount_cents = Column(Integer, nullable=False, default=0)
    external_ref = Column(String(128), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    created_by = Column(String(64), nullable=False, default="import-worker")
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
