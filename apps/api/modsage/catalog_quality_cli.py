"""Read-only catalog inspection without initialization or schema adoption."""

import sqlite3
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from modsage.catalog_quality import catalog_quality_report
from modsage.database import schema_status


def inspect_catalog_quality(database_url, *, stale_after_hours=168, minimum_records=1):
    url = make_url(database_url)
    blocked = {
        "kind": "catalog_quality",
        "schema_version": 1,
        "status": "blocked",
        "read_only": True,
        "external_provider_calls": 0,
        "live_verified": False,
    }
    if url.get_backend_name() == "sqlite":
        if "uri" in url.query or not url.database or url.database == ":memory:":
            return {**blocked, "issues": ["file_backed_sqlite_required"]}
        path = Path(url.database).resolve()
        if not path.is_file():
            return {**blocked, "issues": ["database_missing_or_not_file"]}
        engine = create_engine(
            "sqlite://",
            creator=lambda: sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10),
            poolclass=NullPool,
        )
    elif url.get_backend_name() == "postgresql":
        engine = create_engine(url, poolclass=NullPool)
    else:
        return {**blocked, "issues": ["unsupported_database"]}
    try:
        schema = schema_status(engine)
        if schema["status"] != "current":
            return {**blocked, "issues": ["schema_not_current"], "database_schema": schema}
        with engine.connect() as connection, connection.begin():
            if engine.dialect.name == "postgresql":
                connection.exec_driver_sql(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                )
            else:
                # sqlite3 legacy transaction control otherwise starts no snapshot on SELECT.
                connection.exec_driver_sql("BEGIN")
            factory = sessionmaker(bind=connection, autoflush=False, expire_on_commit=False)
            result = catalog_quality_report(
                factory, stale_after_hours=stale_after_hours, minimum_records=minimum_records
            )
        return {**result, "database_schema": schema, "consistent_snapshot": True}
    finally:
        engine.dispose()
