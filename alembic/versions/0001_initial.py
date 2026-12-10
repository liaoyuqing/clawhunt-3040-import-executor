"""initial schema for the formal import executor

Creates the imp3040 schema, the five tables, the change-log sequence and the
unique indexes that make chunked commits idempotent.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "imp3040"


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS " + SCHEMA)
    op.execute("CREATE SEQUENCE IF NOT EXISTS " + SCHEMA + ".import_change_log_seq")

    op.create_table(
        "import_batch",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("site_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="dry_run"),
        sa.Column("rows_digest", sa.String(length=64), nullable=True),
        sa.Column("schema_version", sa.String(length=32), nullable=False, server_default="v1"),
        sa.Column("parser_version", sa.String(length=32), nullable=False, server_default="v1"),
        sa.Column("fingerprint", sa.String(length=64), nullable=True),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_committed_row_no", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("committed_by", sa.String(length=64), nullable=True),
        sa.Column("commit_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rollback_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_blocks", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False, server_default="dry-run"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index("ix_import_batch_org_id", "import_batch", ["org_id"], schema=SCHEMA)
    op.create_index("ix_import_batch_source_type", "import_batch", ["source_type"], schema=SCHEMA)
    op.create_index("ix_import_batch_status", "import_batch", ["status"], schema=SCHEMA)

    op.create_table(
        "import_source_rows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("row_no", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("row_status", sa.String(length=16), nullable=False, server_default="ok"),
        sa.Column("error_field", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("batch_id", "row_no", name="uq_source_row_batch_no"),
        schema=SCHEMA,
    )
    op.create_index("ix_source_row_batch_id", "import_source_rows", ["batch_id"], schema=SCHEMA)

    op.create_table(
        "import_external_ref",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("natural_key", sa.String(length=255), nullable=False),
        sa.Column("external_id", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "source_type", "natural_key", name="uq_external_ref_key"),
        schema=SCHEMA,
    )
    op.create_index("ix_external_ref_org_id", "import_external_ref", ["org_id"], schema=SCHEMA)

    op.create_table(
        "import_change_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("row_no", sa.Integer(), nullable=False),
        sa.Column("op", sa.String(length=16), nullable=False),
        sa.Column("before_snapshot", postgresql.JSONB(), nullable=True),
        sa.Column("after_snapshot", postgresql.JSONB(), nullable=True),
        sa.Column("row_digest", sa.String(length=64), nullable=True),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "batch_id", "row_no", "row_digest", name="uq_change_log_batch_row_digest"
        ),
        schema=SCHEMA,
    )
    op.create_index("ix_change_log_batch_id", "import_change_log", ["batch_id"], schema=SCHEMA)
    op.create_index("ix_change_log_batch_seq", "import_change_log", ["batch_id", "seq"], schema=SCHEMA)
    op.create_index("ix_change_log_batch_row", "import_change_log", ["batch_id", "row_no"], schema=SCHEMA)

    op.create_table(
        "member_space_business",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("site_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("natural_key", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("category", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("external_ref", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False, server_default="import-worker"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "natural_key", name="uq_business_org_natural_key"),
        schema=SCHEMA,
    )
    op.create_index("ix_business_org_id", "member_space_business", ["org_id"], schema=SCHEMA)
    op.create_index("ix_business_org_key", "member_space_business", ["org_id", "natural_key"], schema=SCHEMA)


def downgrade() -> None:
    for table in (
        "member_space_business",
        "import_change_log",
        "import_external_ref",
        "import_source_rows",
        "import_batch",
    ):
        op.drop_table(table, schema=SCHEMA)
    op.execute("DROP SEQUENCE IF EXISTS " + SCHEMA + ".import_change_log_seq")
