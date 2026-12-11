"""Read-only, aggregate catalog observations; never a claim of live source quality.

Only the columns needed for metadata checks are selected. Raw snapshots, model
prompts, full vectors and provider configuration are neither loaded nor reported.
Callers own schema checks and must use an existing database; this module never
initializes, migrates, repairs, flushes or commits it.
"""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.orm import aliased

from modsage.models import Mod, ModEmbedding, ModRelation, SourceSnapshot


def _utc(value):
    if value is None:
        return None
    # SQLite's DateTime adapter returns naive timestamps for stored UTC values.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _valid_id(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None
        and int(value) < 2**64
    )


def catalog_quality_report(
    session_factory, *, now=None, stale_after_hours=168, minimum_records=1
) -> dict:
    """Count structural coverage and observation age without modifying a record.

    ``passed`` only means the stated metadata checks have no findings. Unknown
    game compatibility remains unknown. ``warning`` preserves usable but partial
    catalogs; callers must not equate it with a failed Steam transport request.
    Age is based on fetched_at, never the author's publication or update time.
    """
    if type(stale_after_hours) is not int or not 1 <= stale_after_hours <= 87600:
        raise ValueError("stale_after_hours must be an integer between 1 and 87600")
    if type(minimum_records) is not int or minimum_records < 1:
        raise ValueError("minimum_records must be a positive integer")
    if now is None:
        now = datetime.now(UTC)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    now = now.astimezone(UTC)
    cutoff = now - timedelta(hours=stale_after_hours)

    fields = {
        name: 0
        for name in (
            "invalid_ids",
            "missing_titles",
            "missing_descriptions",
            "empty_tags",
            "invalid_tags",
            "invalid_source_urls",
            "invalid_content_hashes",
            "missing_publication_times",
            "missing_update_times",
            "source_time_inversions",
            "future_source_times",
        )
    }
    freshness = {name: 0 for name in ("fresh", "stale", "future", "missing")}
    dependencies = {
        "known_mods": 0,
        "unknown_mods": 0,
        "requires_edges": 0,
        "unresolved_target_edges": 0,
        "invalid_target_edges": 0,
        "self_reference_edges": 0,
        "orphan_source_edges": 0,
        "edges_from_unknown_dependencies": 0,
    }
    summaries = {
        "generated": 0,
        "source_chinese": 0,
        "other_or_missing": 0,
        "claimed_but_missing_text": 0,
    }
    metrics = {
        name: {"known": 0, "missing": 0, "invalid": 0} for name in ("subscribers", "favorites")
    }
    claims = {
        "chinese_support": {
            "unknown": 0,
            "author_claimed": 0,
            "translation_available": 0,
            "unrecognized": 0,
        },
        "compatibility_status": {"unknown": 0, "author_claimed": 0, "unrecognized": 0},
    }
    total = with_snapshots = 0
    oldest = newest = None
    source = aliased(Mod)
    target = aliased(Mod)

    with session_factory() as session, session.no_autoflush:
        rows = session.execute(
            select(
                Mod.id,
                (func.length(func.trim(Mod.title, " \t\r\n\v\f")) > 0).label("has_title"),
                (func.length(func.trim(Mod.description, " \t\r\n\v\f")) > 0).label(
                    "has_description"
                ),
                Mod.tags,
                Mod.source_url,
                Mod.content_hash,
                Mod.published_at,
                Mod.updated_at,
                Mod.fetched_at,
                Mod.dependencies_known,
                Mod.subscribers,
                Mod.favorites,
                Mod.chinese_support,
                Mod.compatibility_status,
                Mod.summary_status,
                (func.length(func.trim(Mod.summary_zh, " \t\r\n\v\f")) > 0).label("has_summary"),
                exists().where(SourceSnapshot.mod_id == Mod.id).label("has_snapshot"),
            ).execution_options(yield_per=500)
        )
        for row in rows:
            total += 1
            fields["invalid_ids"] += not _valid_id(row.id)
            fields["missing_titles"] += not bool(row.has_title)
            fields["missing_descriptions"] += not bool(row.has_description)
            tags_valid = isinstance(row.tags, list) and all(
                isinstance(tag, str) and bool(tag.strip()) for tag in row.tags
            )
            fields["invalid_tags"] += not tags_valid
            fields["empty_tags"] += tags_valid and not row.tags
            fields["invalid_source_urls"] += row.source_url != (
                "https://steamcommunity.com/sharedfiles/filedetails/?id=" + row.id
            )
            fields["invalid_content_hashes"] += (
                not isinstance(row.content_hash, str)
                or re.fullmatch(r"[a-f0-9]{64}", row.content_hash) is None
            )
            published, updated, fetched = (
                _utc(row.published_at),
                _utc(row.updated_at),
                _utc(row.fetched_at),
            )
            fields["missing_publication_times"] += published is None
            fields["missing_update_times"] += updated is None
            fields["source_time_inversions"] += bool(published and updated and updated < published)
            fields["future_source_times"] += any(
                value and value > now for value in (published, updated)
            )
            if fetched is None:
                freshness["missing"] += 1
            else:
                oldest = fetched if oldest is None else min(oldest, fetched)
                newest = fetched if newest is None else max(newest, fetched)
                freshness[
                    "future" if fetched > now else "stale" if fetched < cutoff else "fresh"
                ] += 1
            dependencies["known_mods" if row.dependencies_known else "unknown_mods"] += 1
            declared_summary = row.summary_status in ("generated", "source_chinese")
            summaries[
                row.summary_status if declared_summary and row.has_summary else "other_or_missing"
            ] += 1
            summaries["claimed_but_missing_text"] += bool(declared_summary and not row.has_summary)
            for name, counts in metrics.items():
                value = getattr(row, name)
                state = (
                    "missing"
                    if value is None
                    else "known"
                    if type(value) is int and value >= 0
                    else "invalid"
                )
                counts[state] += 1
            for name, counts in claims.items():
                # Counts describe stored declarations only. Do not output arbitrary
                # database values as keys or infer claims from source language.
                value = getattr(row, name)
                counts[value if value in counts else "unrecognized"] += 1
            with_snapshots += bool(row.has_snapshot)
        rows.close()

        edges = session.execute(
            select(
                ModRelation.mod_id,
                ModRelation.target_id,
                source.id.label("source_id"),
                source.dependencies_known,
                target.id.label("target_in_catalog"),
            )
            .outerjoin(source, source.id == ModRelation.mod_id)
            .outerjoin(target, target.id == ModRelation.target_id)
            .where(ModRelation.kind == "requires")
            .execution_options(yield_per=500)
        )
        for row in edges:
            dependencies["requires_edges"] += 1
            dependencies["unresolved_target_edges"] += row.target_in_catalog is None
            dependencies["invalid_target_edges"] += not _valid_id(row.target_id)
            dependencies["self_reference_edges"] += row.target_id == row.mod_id
            dependencies["orphan_source_edges"] += row.source_id is None
            dependencies["edges_from_unknown_dependencies"] += bool(
                row.source_id is not None and not row.dependencies_known
            )
        edges.close()
        snapshot_records = session.scalar(select(func.count()).select_from(SourceSnapshot)) or 0
        vector_rows, vector_mods = session.execute(
            select(func.count(), func.count(func.distinct(ModEmbedding.mod_id))).select_from(
                ModEmbedding
            )
        ).one()

    errors = []
    warnings = []

    def finding(target, code, count):
        if count:
            target.append({"code": code, "count": int(count)})

    for name in (
        "invalid_ids",
        "missing_titles",
        "invalid_tags",
        "invalid_source_urls",
        "invalid_content_hashes",
    ):
        finding(errors, name, fields[name])
    for name in ("invalid_target_edges", "self_reference_edges", "orphan_source_edges"):
        finding(errors, name, dependencies[name])
    finding(errors, "missing_observation_times", freshness["missing"])
    finding(errors, "future_observation_times", freshness["future"])
    for name in (
        "missing_descriptions",
        "empty_tags",
        "missing_publication_times",
        "missing_update_times",
        "source_time_inversions",
        "future_source_times",
    ):
        finding(warnings, name, fields[name])
    finding(warnings, "stale_observations", freshness["stale"])
    finding(warnings, "missing_source_snapshots", total - with_snapshots)
    finding(warnings, "unknown_dependencies", dependencies["unknown_mods"])
    finding(warnings, "unresolved_required_targets", dependencies["unresolved_target_edges"])
    finding(warnings, "missing_summary_text", summaries["claimed_but_missing_text"])
    for name, counts in metrics.items():
        finding(errors, f"invalid_{name}", counts["invalid"])
        finding(warnings, f"missing_{name}", counts["missing"])
    blockers = []
    if total < minimum_records:
        blockers.append("catalog_empty" if not total else "below_minimum_records")
    status = "blocked" if blockers else "failed" if errors else "warning" if warnings else "passed"
    return {
        "kind": "catalog_quality",
        "schema_version": 1,
        "status": status,
        "observed_at": now.isoformat(),
        "read_only": True,
        "network_requests": 0,
        "database_modified": False,
        "live_verified": False,
        "recommendation_quality_verified": False,
        "game_compatibility_verified": False,
        "concurrent_writes_excluded": False,
        "thresholds": {"minimum_records": minimum_records, "stale_after_hours": stale_after_hours},
        "catalog": {"total": total, "fields": fields},
        "freshness": {
            **freshness,
            "based_on": "fetched_at",
            "oldest_observation": oldest.isoformat() if oldest else None,
            "newest_observation": newest.isoformat() if newest else None,
        },
        "dependencies": {**dependencies, "cycles_checked": False},
        "snapshots": {
            "records": snapshot_records,
            "mods_with_snapshot": with_snapshots,
            "mods_without_snapshot": total - with_snapshots,
            "payloads_verified": False,
        },
        "summaries": {**summaries, "semantic_quality_verified": False},
        "metrics": {**metrics, "values_verified": False},
        "claims": {**claims, "claims_verified": False},
        "embeddings": {
            "stored_rows": vector_rows,
            "indexed_mods": vector_mods,
            "freshness_verified": False,
        },
        "blockers": blockers,
        "errors": errors,
        "warnings": warnings,
        "issue_codes": blockers + [item["code"] for item in errors + warnings],
    }
