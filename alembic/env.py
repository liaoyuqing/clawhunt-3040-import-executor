"""Alembic environment.  The database URL comes from IMPORT_DATABASE_URL."""
from __future__ import annotations

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import Base
from app.models import (  # noqa: F401
    ImportBatch,
    ImportChangeLog,
    ImportExternalRef,
    ImportSourceRow,
    MemberSpaceBusiness,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    env_url = os.environ.get("IMPORT_DATABASE_URL", "").strip()
    if env_url:
        return env_url
    return config.get_main_option("sqlalchemy.url")


def _schema() -> str:
    """Schema this project owns, and where its alembic_version table lives.

    The version table is kept inside the project schema on purpose: one
    PostgreSQL database can host several unrelated projects, and a shared
    public.alembic_version would make "upgrade head" a no-op for whoever is
    not the owner of that single row.
    """

    name = os.environ.get("IMPORT_SCHEMA", "").strip() or "imp3040"
    return name.replace('"', "")


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table="alembic_version",
        version_table_schema=_schema(),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    schema = _schema()
    connectable = engine_from_config(
        {"sqlalchemy.url": _database_url()},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.begin() as schema_connection:
        schema_connection.exec_driver_sql('CREATE SCHEMA IF NOT EXISTS "' + schema + '"')
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table="alembic_version",
            version_table_schema=schema,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
