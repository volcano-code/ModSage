"""Bounded, isolated Steam acceptance; never opens the application database.

Transport injection is exclusively for contract tests and is visibly labelled
as fixture evidence. The public CLI accepts neither an endpoint nor a database.
"""

import asyncio
import hashlib
import json
import math
import time
from datetime import UTC, datetime

import httpx
from sqlalchemy import select

from modsage.catalog_quality import catalog_quality_report
from modsage.database import init_database, make_database
from modsage.ingestion import import_items
from modsage.models import Mod
from modsage.sources.steam import APP_ID, SteamClient, SteamSourceError

MAX_HTTP_ATTEMPTS = 12
NETWORK_TIMEOUT_SECONDS = 90


class _RequestBudgetExceeded(SteamSourceError):
    pass


def _manifest(factory):
    with factory() as session:
        rows = session.execute(
            select(Mod.id, Mod.content_hash, Mod.fetched_at).order_by(Mod.id)
        ).all()
    return [
        {
            "id": row.id,
            "source_url": "https://steamcommunity.com/sharedfiles/filedetails/?id=" + row.id,
            "source_content_hash": row.content_hash,
            "observed_at": row.fetched_at.replace(tzinfo=UTC).isoformat()
            if row.fetched_at.tzinfo is None
            else row.fetched_at.astimezone(UTC).isoformat(),
        }
        for row in rows
    ]


async def run_steam_acceptance(
    *,
    api_key: str = "",
    live: bool = False,
    limit: int = 20,
    sort: str = "updated",
    transport: httpx.AsyncBaseTransport | None = None,
    max_http_attempts: int = MAX_HTTP_ATTEMPTS,
    timeout_seconds: float = NETWORK_TIMEOUT_SECONDS,
) -> dict:
    """Import at most 100 authenticated discoveries into a disposable memory DB.

    Bounds can only be lowered by internal callers. Every HTTP attempt, including
    retries and cursor pages, consumes the same request budget. Unknown metadata
    is reported independently from successful authenticated transport/import.
    """
    started = time.monotonic()
    report = {
        "kind": "steam_catalog_acceptance",
        "schema_version": 1,
        "status": "blocked",
        "mode": "http_fixture_only" if transport is not None else "live_steam",
        "source": "steam_web_api",
        "app_id": APP_ID,
        "checked_at": datetime.now(UTC).isoformat(),
        "live_requested": live is True,
        "live_verified": False,
        "application_database_accessed": False,
        "catalog_persisted": False,
        "model_calls": 0,
        "full_workshop_coverage_verified": False,
        "recommendation_quality_verified": False,
        "game_compatibility_verified": False,
        "http_attempts": {"total": 0, "discovery": 0, "details": 0},
        "discovered": 0,
        "valid_details": 0,
        "imported": 0,
        "omitted_or_rejected": 0,
        "sample_limit_reached": False,
        "all_discovered_items_imported": False,
        "source_warning_count": 0,
        "quality": None,
        "source_manifest": [],
        "errors": [],
        "warnings": [],
    }
    if (
        type(limit) is not int
        or not 1 <= limit <= 100
        or not isinstance(sort, str)
        or sort not in {"updated", "newest", "popular"}
        or type(max_http_attempts) is not int
        or not 1 <= max_http_attempts <= MAX_HTTP_ATTEMPTS
        or type(timeout_seconds) not in {int, float}
        or not math.isfinite(timeout_seconds)
        or not 0 < timeout_seconds <= NETWORK_TIMEOUT_SECONDS
    ):
        report["errors"] = ["invalid_acceptance_options"]
        return report
    report["limits"] = {
        "sample_limit": limit,
        "sort": sort,
        "http_attempts": max_http_attempts,
        "network_timeout_seconds": timeout_seconds,
    }
    if live is not True:
        report["errors"] = ["explicit_live_required"]
        return report
    if not isinstance(api_key, str) or not api_key.strip():
        report["errors"] = ["steam_key_missing"]
        return report
    api_key = api_key.strip()
    if len(api_key) > 256 or not all(33 <= ord(char) <= 126 for char in api_key):
        report["errors"] = ["steam_key_invalid"]
        return report

    async def count_attempt(request):
        if report["http_attempts"]["total"] >= max_http_attempts:
            raise _RequestBudgetExceeded("request_budget_exhausted")
        report["http_attempts"]["total"] += 1
        role = "discovery" if request.method == "GET" else "details"
        report["http_attempts"][role] += 1

    engine = None
    try:
        async with asyncio.timeout(timeout_seconds):
            async with httpx.AsyncClient(
                transport=transport,
                timeout=httpx.Timeout(20, connect=5),
                follow_redirects=False,
                headers={"User-Agent": "ModSage/0.6 Steam acceptance"},
                event_hooks={"request": [count_attempt]},
            ) as http:
                steam = SteamClient(api_key=api_key, client=http)
                ids = await steam.query_files(sort=sort, limit=limit)
                report["discovered"] = len(ids)
                report["sample_limit_reached"] = len(ids) == limit
                if not ids:
                    report.update(status="failed", errors=["steam_empty_discovery"])
                    return report
                items = await steam.get_details(ids)
                # Upstream warnings can contain arbitrary values; never publish them.
                report["source_warning_count"] = len(steam.last_warnings)
        report["valid_details"] = len(items)
        report["omitted_or_rejected"] = len(set(ids) - {item.id for item in items})
        if not items:
            report.update(status="failed", errors=["steam_no_valid_details"])
            return report

        # A fixed URL, independent of settings/.env/CLI, cannot select production.
        engine, factory = make_database("sqlite:///:memory:")
        init_database(engine)
        with factory.begin() as session:
            counts = import_items(session, items)
        report["imported"] = counts["imported"]
        report["quality"] = catalog_quality_report(factory)
        report["source_manifest"] = _manifest(factory)
        report["source_manifest_sha256"] = hashlib.sha256(
            json.dumps(report["source_manifest"], sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        complete = report["imported"] == report["discovered"] == report["valid_details"]
        report["all_discovered_items_imported"] = complete
        if not complete:
            report.update(status="partial", errors=["steam_incomplete_details"])
        elif report["quality"]["status"] in {"failed", "blocked"}:
            report.update(status="failed", errors=["catalog_quality_failed"])
        else:
            report["status"] = "succeeded"
            report["live_verified"] = transport is None
        if report["quality"]["status"] == "warning":
            report["warnings"].append("catalog_quality_has_warnings")
        if not report["sample_limit_reached"]:
            report["warnings"].append("requested_sample_size_not_reached")
        if report["source_warning_count"]:
            report["warnings"].append("steam_source_reported_warnings")
    except _RequestBudgetExceeded:
        report.update(status="failed", errors=["http_attempt_budget_exhausted"])
    except TimeoutError:
        report.update(status="failed", errors=["network_timeout"])
    except SteamSourceError:
        report.update(status="failed", errors=["steam_request_failed"])
    except Exception:
        # SQL, URLs, arbitrary upstream data and credentials never enter the report.
        report.update(status="failed", errors=["acceptance_execution_failed"])
    finally:
        if engine is not None:
            engine.dispose()
        report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return report
