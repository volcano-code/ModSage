"""Synthetic HTTP contracts for the real isolated-import path; never live evidence."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from modsage.steam_acceptance import run_steam_acceptance

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/steam_acceptance.py"
SECRET = "private-key-sentinel"
RAW_MARKER = "upstream-private-text-sentinel"


def detail(identifier, **overrides):
    return {
        "publishedfileid": identifier,
        "result": 1,
        "consumer_app_id": 1142710,
        "title": "SYNTHETIC CONTRACT FIXTURE " + RAW_MARKER,
        "description": "SYNTHETIC CONTRACT FIXTURE " + RAW_MARKER,
        "creator": RAW_MARKER,
        "tags": [{"tag": "mod"}, {"tag": "Units"}],
        "time_created": 1700000000,
        "time_updated": 1700100000,
        "visibility": 0,
        "subscriptions": 0,
        "favorited": 0,
        **overrides,
    }


def payload(rows, **extra):
    return httpx.Response(200, json={"response": {"publishedfiledetails": rows, **extra}})


def responder(rows=None):
    def respond(request):
        assert request.url.host == "api.steampowered.com"
        assert request.url.scheme == "https"
        assert SECRET not in str(request.url)
        if request.method == "GET":
            assert request.headers["x-webapi-key"] == SECRET
            return payload(
                [
                    {"publishedfileid": "101", "children": [{"publishedfileid": "200"}]},
                    {"publishedfileid": "102", "children": []},
                ]
            )
        assert "x-webapi-key" not in request.headers
        return payload(rows if rows is not None else [detail("101"), detail("102")])

    return respond


@pytest.mark.asyncio
async def test_actual_import_preserves_query_dependencies_and_reports_fixture_honestly():
    report = await run_steam_acceptance(
        api_key=SECRET, live=True, limit=2, transport=httpx.MockTransport(responder())
    )
    assert report["status"] == "succeeded"
    assert report["mode"] == "http_fixture_only"
    assert report["live_verified"] is False
    assert report["discovered"] == report["valid_details"] == report["imported"] == 2
    assert report["all_discovered_items_imported"] is True
    assert report["http_attempts"] == {"total": 2, "discovery": 1, "details": 1}
    assert report["quality"]["catalog"]["total"] == 2
    assert report["quality"]["dependencies"]["known_mods"] == 2
    assert report["quality"]["dependencies"]["unresolved_target_edges"] == 1
    assert report["quality"]["snapshots"]["records"] == 2
    assert report["quality"]["status"] == "warning"
    assert {row["id"] for row in report["source_manifest"]} == {"101", "102"}
    assert (
        report["source_manifest_sha256"]
        == hashlib.sha256(
            json.dumps(report["source_manifest"], sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )
    encoded = json.dumps(report)
    assert SECRET not in encoded and RAW_MARKER not in encoded
    assert report["application_database_accessed"] is False
    assert report["catalog_persisted"] is False
    assert report["model_calls"] == 0
    assert report["full_workshop_coverage_verified"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "live,key,code", [(False, SECRET, "explicit_live_required"), (True, "", "steam_key_missing")]
)
async def test_permission_and_missing_key_block_before_http_or_database(
    monkeypatch, live, key, code
):
    def forbidden(*args, **kwargs):
        pytest.fail("Blocked acceptance must not create a client or a database")

    monkeypatch.setattr("modsage.steam_acceptance.make_database", forbidden)
    monkeypatch.setattr(httpx, "AsyncClient", forbidden)
    report = await run_steam_acceptance(api_key=key, live=live)
    assert report["status"] == "blocked" and report["errors"] == [code]
    assert report["http_attempts"]["total"] == 0


@pytest.mark.asyncio
async def test_partial_details_never_pass_as_complete_import():
    report = await run_steam_acceptance(
        api_key=SECRET,
        live=True,
        limit=2,
        transport=httpx.MockTransport(responder([detail("101")])),
    )
    assert report["status"] == "partial"
    assert report["imported"] == 1 and report["omitted_or_rejected"] == 1
    assert report["all_discovered_items_imported"] is False
    assert report["live_verified"] is False
    assert report["errors"] == ["steam_incomplete_details"]


@pytest.mark.asyncio
async def test_less_than_requested_cap_is_visible_and_not_a_detail_failure():
    report = await run_steam_acceptance(
        api_key=SECRET, live=True, limit=20, transport=httpx.MockTransport(responder())
    )
    assert report["status"] == "succeeded"
    assert report["sample_limit_reached"] is False
    assert "requested_sample_size_not_reached" in report["warnings"]
    assert report["all_discovered_items_imported"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("empty_stage", ["discovery", "details"])
async def test_empty_or_wrong_game_details_are_not_success(empty_stage):
    def respond(request):
        if empty_stage == "discovery":
            return payload([])
        return responder([detail("101", consumer_app_id=1), detail("102", result=9)])(request)

    report = await run_steam_acceptance(
        api_key=SECRET, live=True, limit=2, transport=httpx.MockTransport(respond)
    )
    assert report["status"] == "failed"
    assert report["imported"] == 0
    assert report["source_manifest"] == []


@pytest.mark.asyncio
async def test_upstream_warning_values_are_never_exported():
    report = await run_steam_acceptance(
        api_key=SECRET,
        live=True,
        limit=2,
        transport=httpx.MockTransport(
            responder([detail("101"), detail("102", file_type=SECRET + RAW_MARKER)])
        ),
    )
    assert report["source_warning_count"] == 1
    assert report["status"] == "partial"
    assert SECRET not in json.dumps(report) and RAW_MARKER not in json.dumps(report)


@pytest.mark.asyncio
async def test_budget_counts_retries_and_stops_before_an_extra_http_attempt():
    attempts = []

    def respond(request):
        attempts.append(request)
        return httpx.Response(429, headers={"Retry-After": "0"}, text=SECRET)

    report = await run_steam_acceptance(
        api_key=SECRET,
        live=True,
        max_http_attempts=2,
        transport=httpx.MockTransport(respond),
    )
    assert len(attempts) == report["http_attempts"]["total"] == 2
    assert report["errors"] == ["http_attempt_budget_exhausted"]
    assert report["status"] == "failed"


@pytest.mark.asyncio
async def test_pagination_shares_the_same_budget():
    attempts = []

    def respond(request):
        attempts.append(request)
        index = len(attempts)
        return payload([{"publishedfileid": str(index)}], next_cursor=str(index))

    report = await run_steam_acceptance(
        api_key=SECRET,
        live=True,
        limit=10,
        max_http_attempts=3,
        transport=httpx.MockTransport(respond),
    )
    assert len(attempts) == 3
    assert report["errors"] == ["http_attempt_budget_exhausted"]
    assert report["http_attempts"]["details"] == 0


@pytest.mark.asyncio
async def test_network_has_total_timeout_not_only_per_request_timeout():
    async def slow(request):
        await asyncio.sleep(0.1)
        return payload([])

    report = await run_steam_acceptance(
        api_key=SECRET, live=True, timeout_seconds=0.005, transport=httpx.MockTransport(slow)
    )
    assert report["status"] == "failed"
    assert report["errors"] == ["network_timeout"]


@pytest.mark.asyncio
async def test_import_failure_does_not_leak_exception_or_leave_success(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError(SECRET + RAW_MARKER)

    monkeypatch.setattr("modsage.steam_acceptance.import_items", fail)
    report = await run_steam_acceptance(
        api_key=SECRET, live=True, limit=2, transport=httpx.MockTransport(responder())
    )
    assert report["status"] == "failed"
    assert report["errors"] == ["acceptance_execution_failed"]
    assert report["source_manifest"] == []
    assert SECRET not in json.dumps(report)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options",
    [
        {"limit": 0},
        {"limit": True},
        {"max_http_attempts": 13},
        {"timeout_seconds": float("nan")},
        {"sort": "invalid"},
    ],
)
async def test_invalid_options_are_rejected_without_requests(options):
    report = await run_steam_acceptance(api_key=SECRET, live=True, **options)
    assert report["status"] == "blocked"
    assert report["errors"] == ["invalid_acceptance_options"]
    assert report["http_attempts"]["total"] == 0


@pytest.mark.parametrize("live", [False, True])
def test_actual_cli_ignores_dotenv_app_database_and_model_settings(tmp_path, live):
    database = tmp_path / "production.db"
    database.write_bytes(b"SENTINEL application database must not be opened")
    (tmp_path / ".env").write_text("MODSAGE_STEAM_API_KEY=" + SECRET)
    env = {key: value for key, value in os.environ.items() if not key.startswith("MODSAGE_")}
    env.update(MODSAGE_DATABASE_URL=f"sqlite:///{database}", MODSAGE_LLM_TIMEOUT_SECONDS=RAW_MARKER)
    original = database.read_bytes()
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *(["--live"] if live else [])],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report["errors"] == ["steam_key_missing" if live else "explicit_live_required"]
    assert report["http_attempts"]["total"] == 0
    assert database.read_bytes() == original
    assert {path.name for path in tmp_path.iterdir()} == {"production.db", ".env"}
    assert SECRET not in result.stdout + result.stderr
    assert RAW_MARKER not in result.stdout + result.stderr
