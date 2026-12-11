"""Read-only CLI inspection of existing application databases."""

import hashlib
import json
import os
import subprocess
import sys

from sqlalchemy import text

from modsage.database import init_database, make_database
from modsage.ingestion import import_items


def invoke(tmp_path, database, *arguments):
    env = {key: value for key, value in os.environ.items() if not key.startswith("MODSAGE_")}
    env["MODSAGE_DATABASE_URL"] = f"sqlite:///{database}"
    result = subprocess.run(
        [sys.executable, "-m", "modsage.cli", "catalog-quality", *arguments],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    return result, json.loads(result.stdout)


def test_missing_database_and_parent_are_not_created(tmp_path):
    target = tmp_path / "absent" / "catalog.db"
    result, report = invoke(tmp_path, target)
    assert result.returncode == 1 and report["status"] == "blocked"
    assert report["issues"] == ["database_missing_or_not_file"]
    assert not target.parent.exists()


def test_existing_catalog_is_inspected_without_any_file_change(tmp_path, item_factory):
    path = tmp_path / "catalog.db"
    engine, factory = make_database(f"sqlite:///{path}")
    init_database(engine)
    with factory.begin() as session:
        import_items(session, [item_factory()])
    engine.dispose()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    result, report = invoke(tmp_path, path)
    assert result.returncode == 0 and report["status"] == "passed"
    assert report["catalog"]["total"] == 1
    assert report["read_only"] is True and report["network_requests"] == 0
    assert report["database_schema"]["status"] == "current"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    result, report = invoke(tmp_path, path, "--minimum-records", "2")
    assert result.returncode == 1 and report["status"] == "blocked"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_legacy_schema_is_reported_without_adoption(tmp_path):
    path = tmp_path / "legacy.db"
    engine, _ = make_database(f"sqlite:///{path}")
    init_database(engine)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE alembic_version"))
    engine.dispose()
    before = path.read_bytes()
    result, report = invoke(tmp_path, path)
    assert result.returncode == 1 and report["status"] == "blocked"
    assert report["database_schema"]["status"] == "legacy"
    assert path.read_bytes() == before


def test_unknown_dependencies_are_warning_and_optional_strict_failure(tmp_path, item_factory):
    path = tmp_path / "catalog.db"
    engine, factory = make_database(f"sqlite:///{path}")
    init_database(engine)
    with factory.begin() as session:
        import_items(session, [item_factory(dependencies_known=False)])
    engine.dispose()
    result, report = invoke(tmp_path, path)
    assert result.returncode == 0 and report["status"] == "warning"
    assert "unknown_dependencies" in report["issue_codes"]
    strict, _ = invoke(tmp_path, path, "--strict")
    assert strict.returncode == 1
