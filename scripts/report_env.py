"""Record the middleware facts used by the evidence run.

Prints the PostgreSQL server version, the pgvector extension version, the
schema objects and the Redis server/db in use.  Credentials are supplied
through environment variables at run time and are never printed.
"""
from __future__ import annotations

import os
import sys

import redis
import sqlalchemy as sa


def main() -> int:
    database_url = os.environ.get("IMPORT_DATABASE_URL", "")
    redis_url = os.environ.get("IMPORT_REDIS_URL", "")
    schema = os.environ.get("IMPORT_SCHEMA", "imp3040")

    print("# middleware evidence")
    print("# credentials: supplied via IMPORT_DATABASE_URL / IMPORT_REDIS_URL at run time, never printed")
    print()

    engine = sa.create_engine(database_url, poolclass=sa.pool.NullPool)
    with engine.connect() as conn:
        version = conn.execute(sa.text("select version()")).scalar()
        print("PostgreSQL version: " + str(version))
        pgv = conn.execute(
            sa.text("select extversion from pg_extension where extname = 'vector'")
        ).scalar()
        print("pgvector version: " + (str(pgv) if pgv else "not installed"))
        tables = [
            row[0]
            for row in conn.execute(
                sa.text(
                    "select table_name from information_schema.tables "
                    "where table_schema = :s order by table_name"
                ),
                {"s": schema},
            )
        ]
        print("schema: " + schema)
        print("tables: " + (", ".join(tables) if tables else "none"))
        seqs = [
            row[0]
            for row in conn.execute(
                sa.text(
                    "select sequence_name from information_schema.sequences "
                    "where sequence_schema = :s order by sequence_name"
                ),
                {"s": schema},
            )
        ]
        print("sequences: " + (", ".join(seqs) if seqs else "none"))
    engine.dispose()
    print()

    client = redis.Redis.from_url(redis_url, decode_responses=True)
    try:
        server = client.info("server")
        print("Redis server version: " + str(server.get("redis_version")))
        print("Redis mode: " + str(server.get("redis_mode")))
        print("Redis db index in use: " + str(client.connection_pool.connection_kwargs.get("db")))
        print("Redis ping: " + str(client.ping()))
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
