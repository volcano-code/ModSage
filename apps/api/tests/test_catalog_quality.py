"""Quality observations use isolated fixtures, never an asserted live catalog."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, event, select
from sqlalchemy.orm import sessionmaker

from modsage.catalog_quality import catalog_quality_report
from modsage.ingestion import import_items
from modsage.models import Mod, ModEmbedding, ModRelation, SourceSnapshot

NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)


def add_item(database, item_factory, identifier="10001", **overrides):
    values = {
        "fetched_at": NOW,
        "published_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=2),
    }
    values.update(overrides)
    item = item_factory(identifier, **values)
    with database.begin() as session:
        import_items(session, [item])
    return item


def test_empty_catalog_is_blocked_and_has_no_success_claims(database):
    report = catalog_quality_report(database, now=NOW)
    assert report["status"] == "blocked"
    assert report["blockers"] == ["catalog_empty"]
    assert report["catalog"]["total"] == 0
    assert report["freshness"]["oldest_observation"] is None
    assert report["snapshots"]["records"] == 0
    assert not report["live_verified"]
    assert not report["recommendation_quality_verified"]
    assert not report["game_compatibility_verified"]


def test_minimum_size_is_an_explicit_requirement(database, item_factory):
    add_item(database, item_factory)
    report = catalog_quality_report(database, now=NOW, minimum_records=2)
    assert report["status"] == "blocked"
    assert report["issue_codes"] == ["below_minimum_records"]
    assert report["catalog"]["total"] == 1
    assert report["thresholds"]["minimum_records"] == 2


def test_age_uses_observation_time_with_inclusive_fresh_boundary(database, item_factory):
    cutoff = NOW - timedelta(hours=168)
    for identifier, fetched in (
        ("10001", NOW),
        ("10002", cutoff),
        ("10003", cutoff - timedelta(seconds=1)),
        ("10004", NOW + timedelta(seconds=1)),
    ):
        add_item(
            database,
            item_factory,
            identifier,
            fetched_at=fetched,
            published_at=NOW - timedelta(days=1000),
            updated_at=NOW - timedelta(days=999),
        )
    report = catalog_quality_report(database, now=NOW)
    assert report["freshness"] == {
        "fresh": 2,
        "stale": 1,
        "future": 1,
        "missing": 0,
        "based_on": "fetched_at",
        "oldest_observation": (cutoff - timedelta(seconds=1)).isoformat(),
        "newest_observation": (NOW + timedelta(seconds=1)).isoformat(),
    }
    assert report["status"] == "failed"
    assert "future_observation_times" in report["issue_codes"]
    assert "stale_observations" in report["issue_codes"]


def test_unknown_dependencies_are_not_interpreted_as_an_empty_dependency_list(
    database, item_factory
):
    add_item(database, item_factory, required_ids=["10002", "10003"])
    add_item(database, item_factory, "10002")
    with database.begin() as session:
        session.get(Mod, "10001").dependencies_known = False
    report = catalog_quality_report(database, now=NOW)
    assert report["dependencies"]["known_mods"] == 1
    assert report["dependencies"]["unknown_mods"] == 1
    assert report["dependencies"]["requires_edges"] == 2
    assert report["dependencies"]["unresolved_target_edges"] == 1
    assert report["dependencies"]["edges_from_unknown_dependencies"] == 2
    assert report["status"] == "warning"
    assert set(report["issue_codes"]) == {"unknown_dependencies", "unresolved_required_targets"}


def test_metadata_pass_preserves_unknown_game_claims(database, item_factory):
    add_item(
        database,
        item_factory,
        description=(
            "这是独立测试夹具的中文说明，它只表示作者页面语言，不能代表游戏内汉化或组合兼容。"
            "这段额外文字用于确认来源摘录的记录方式，不描述任何真实模组。"
        ),
    )
    report = catalog_quality_report(database, now=NOW)
    assert report["status"] == "passed"
    assert report["issue_codes"] == []
    assert report["summaries"]["source_chinese"] == 1
    assert report["summaries"]["semantic_quality_verified"] is False
    assert report["game_compatibility_verified"] is False
    assert report["claims"]["chinese_support"]["unknown"] == 1
    assert report["claims"]["compatibility_status"]["unknown"] == 1
    assert report["claims"]["claims_verified"] is False
    with database() as session:
        mod = session.get(Mod, "10001")
        assert mod.chinese_support == mod.compatibility_status == "unknown"


def test_zero_metrics_are_known_and_missing_metrics_only_warn(database, item_factory):
    add_item(database, item_factory, "10001", subscribers=0, favorites=0)
    add_item(database, item_factory, "10002", subscribers=None, favorites=None)
    report = catalog_quality_report(database, now=NOW)
    assert report["metrics"] == {
        "subscribers": {"known": 1, "missing": 1, "invalid": 0},
        "favorites": {"known": 1, "missing": 1, "invalid": 0},
        "values_verified": False,
    }
    assert report["status"] == "warning"
    assert report["errors"] == []
    assert set(report["issue_codes"]) == {"missing_subscribers", "missing_favorites"}


def test_mixed_metrics_count_negative_and_invalid_stored_types_as_errors(database, item_factory):
    for identifier, value in (
        ("10001", 0),
        ("10002", None),
        ("10003", -1),
        ("10004", "invalid-private-counter"),
        ("10005", 1.5),
    ):
        # SQLite can retain bad types in INTEGER columns. PostgreSQL rejects
        # them on write; this report still checks the observed Python value.
        add_item(database, item_factory, identifier, subscribers=value, favorites=value)
    report = catalog_quality_report(database, now=NOW)
    assert report["status"] == "failed"
    for name in ("subscribers", "favorites"):
        assert report["metrics"][name] == {"known": 1, "missing": 1, "invalid": 3}
    assert {item["code"]: item["count"] for item in report["errors"]} == {
        "invalid_subscribers": 3,
        "invalid_favorites": 3,
    }
    assert "invalid-private-counter" not in json.dumps(report)


def test_stored_claims_are_counted_without_verification_or_raw_labels(database, item_factory):
    for identifier in ("10001", "10002", "10003"):
        add_item(database, item_factory, identifier)
    with database.begin() as session:
        session.get(Mod, "10001").chinese_support = "author_claimed"
        session.get(Mod, "10002").chinese_support = "translation_available"
        session.get(Mod, "10003").compatibility_status = "private-unexpected-label"
        session.get(Mod, "10001").compatibility_status = "author_claimed"
    report = catalog_quality_report(database, now=NOW)
    assert report["claims"] == {
        "chinese_support": {
            "unknown": 1,
            "author_claimed": 1,
            "translation_available": 1,
            "unrecognized": 0,
        },
        "compatibility_status": {"unknown": 1, "author_claimed": 1, "unrecognized": 1},
        "claims_verified": False,
    }
    assert "private-unexpected-label" not in json.dumps(report)
    assert not report["game_compatibility_verified"]


def test_bad_metadata_is_counted_without_returning_untrusted_content(database, item_factory):
    secret = "NEVER-REPORT-THIS-UNTRUSTED-SOURCE-TEXT"
    add_item(database, item_factory, description=secret, raw={"private": secret})
    with database.begin() as session:
        mod = session.get(Mod, "10001")
        mod.title = " \t\n"
        mod.description = " \t\n"
        mod.tags = {"invalid": secret}
        mod.content_hash = secret
        mod.source_url = "https://example.invalid/" + secret
        mod.published_at = NOW + timedelta(days=1)
        mod.updated_at = NOW
        session.execute(delete(SourceSnapshot))
        session.add(
            Mod(
                id="18446744073709551616",
                title=secret,
                source_url="https://steamcommunity.com/sharedfiles/filedetails/?id=18446744073709551616",
                content_hash="b" * 64,
                fetched_at=NOW,
            )
        )
    report = catalog_quality_report(database, now=NOW)
    assert report["status"] == "failed"
    fields = report["catalog"]["fields"]
    assert fields["invalid_ids"] == fields["missing_titles"] == fields["invalid_tags"] == 1
    assert fields["invalid_source_urls"] == fields["invalid_content_hashes"] == 1
    assert fields["missing_descriptions"] == 2
    assert fields["future_source_times"] == fields["source_time_inversions"] == 1
    assert report["snapshots"]["mods_without_snapshot"] == 2
    assert secret not in json.dumps(report)
    assert "18446744073709551616" not in json.dumps(report)


def test_invalid_and_self_referencing_dependencies_have_separate_counts(database, item_factory):
    add_item(database, item_factory)
    with database.begin() as session:
        for target in ("10001", "invalid-private-target", "10002"):
            session.add(
                ModRelation(
                    mod_id="10001",
                    kind="requires",
                    target_id=target,
                    source_url="https://steamcommunity.com/sharedfiles/filedetails/?id=10001",
                    observed_at=NOW,
                )
            )
    report = catalog_quality_report(database, now=NOW)
    assert report["dependencies"]["requires_edges"] == 3
    assert report["dependencies"]["invalid_target_edges"] == 1
    assert report["dependencies"]["self_reference_edges"] == 1
    assert report["dependencies"]["unresolved_target_edges"] == 2
    assert report["status"] == "failed"
    assert "invalid-private-target" not in json.dumps(report)


def test_derived_record_counts_do_not_claim_valid_vectors_or_generated_text(database, item_factory):
    add_item(database, item_factory)
    with database.begin() as session:
        mod = session.get(Mod, "10001")
        mod.summary_status = "generated"
        mod.summary_zh = " "
        for namespace in ("a" * 64, "b" * 64):
            session.add(
                ModEmbedding(
                    mod_id="10001",
                    namespace=namespace,
                    document_hash="c" * 64,
                    model="private-model-name",
                    dimensions=2,
                    vector=[1.0, 0.0],
                    created_at=NOW,
                )
            )
    report = catalog_quality_report(database, now=NOW)
    assert report["embeddings"] == {
        "stored_rows": 2,
        "indexed_mods": 1,
        "freshness_verified": False,
    }
    assert report["summaries"]["generated"] == 0
    assert report["summaries"]["claimed_but_missing_text"] == 1
    assert "missing_summary_text" in report["issue_codes"]
    assert "private-model-name" not in json.dumps(report)


def test_report_runs_on_sqlite_read_only_connection_and_only_selects(
    database, item_factory, monkeypatch
):
    add_item(database, item_factory)
    path = Path(database.kw["bind"].url.database)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    engine = create_engine(f"sqlite:///file:{path.as_posix()}?mode=ro&uri=true")
    statements = []

    @event.listens_for(engine, "before_cursor_execute")
    def no_writes(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)
        assert statement.lstrip().upper().startswith("SELECT ")

    def no_http(*args, **kwargs):
        raise AssertionError("The offline quality report must never create an HTTP client")

    monkeypatch.setattr("httpx.Client", no_http)
    monkeypatch.setattr("httpx.AsyncClient", no_http)
    try:
        factory = sessionmaker(bind=engine)
        first = catalog_quality_report(factory, now=NOW)
        second = catalog_quality_report(factory, now=NOW)
        assert first == second
        assert first["status"] == "passed"
    finally:
        engine.dispose()
    assert statements
    assert all("source_snapshots.raw" not in statement for statement in statements)
    assert all("mod_embeddings.vector" not in statement for statement in statements)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    with database() as session:
        assert session.scalar(select(Mod.id)) == "10001"


@pytest.mark.parametrize(
    "options",
    [
        {"stale_after_hours": 0},
        {"stale_after_hours": True},
        {"stale_after_hours": 1.5},
        {"stale_after_hours": 87601},
        {"minimum_records": 0},
        {"minimum_records": True},
        {"now": NOW.replace(tzinfo=None)},
    ],
)
def test_invalid_report_parameters_are_rejected_before_database_access(options):
    def never_open():
        raise AssertionError("Validation must happen before connecting")

    with pytest.raises(ValueError):
        catalog_quality_report(never_open, **options)
