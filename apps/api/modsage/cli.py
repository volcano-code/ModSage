import argparse
import asyncio
import json
import logging
import re
import sys

from sqlalchemy import create_engine

from modsage.config import get_settings
from modsage.database import init_database, make_database, schema_status
from modsage.digests import build_digest
from modsage.embeddings import backfill_embeddings, embedding_status
from modsage.enrichment import enrich_mods
from modsage.ingestion import sync_ids
from modsage.jobs import enqueue_refresh, list_jobs, run_worker, sync_status
from modsage.recommendation_jobs import run_recommendation_worker


def parse_ids(values):
    ids = [x.strip() for value in values for x in value.split(",") if x.strip()]
    if not ids or len(ids) > 1000 or any(not re.fullmatch(r"[1-9][0-9]{0,19}", x) for x in ids):
        raise ValueError("Provide 1–1000 valid Workshop IDs")
    if any(int(x) > 2**64 - 1 for x in ids):
        raise ValueError("Workshop IDs must fit uint64")
    return list(dict.fromkeys(ids))


async def execute(args, settings, session_factory):
    if args.command == "preflight":
        from modsage.provider_checks import preflight

        return preflight(session_factory, settings)
    if args.command == "provider-check":
        from modsage.provider_checks import provider_check

        return await provider_check(
            session_factory,
            settings,
            scope=args.scope,
            live=args.live,
            mod_id=args.mod_id,
            query=args.query,
        )
    if args.command == "usage":
        from modsage.provider_usage import usage_report

        return usage_report(session_factory, settings, limit=args.limit)
    if args.command == "recommendation-worker":
        return await run_recommendation_worker(session_factory, settings, once=args.once)
    if args.command == "embedding-status":
        return embedding_status(session_factory, settings)
    if args.command == "embed":
        return await backfill_embeddings(
            session_factory, settings, limit=args.limit, batch_size=args.batch_size
        )
    if args.command in {"init-db", "db-upgrade"}:
        from modsage import __version__

        with session_factory() as session:
            schema = schema_status(session.get_bind())
        return {"status": "ready", "application_version": __version__, "schema": schema}
    if args.command == "enqueue-refresh":
        return enqueue_refresh(
            session_factory, settings, idempotency_key=args.key, source=args.source
        )
    if args.command == "worker":
        return await run_worker(session_factory, settings, once=args.once)
    if args.command == "jobs":
        return {
            "items": list_jobs(session_factory, args.limit),
            "sync": sync_status(session_factory, settings),
        }
    if args.command == "digest":
        with session_factory.begin() as session:
            return build_digest(session, refresh=args.refresh)
    if args.command == "enrich":
        result = await enrich_mods(session_factory, settings, args.limit)
        if result["generated"]:
            with session_factory.begin() as session:
                build_digest(session, refresh=True)
        return result
    from modsage.sources.steam import SteamClient

    steam = SteamClient(api_key=settings.steam_api_key or None)
    try:
        if args.command == "sync":
            ids = parse_ids(args.ids)
            mode = "ids"
        elif args.command == "collection":
            ids = await steam.get_collection_ids(parse_ids([args.id])[0])
            mode = "collection"
        else:
            if args.public:
                ids = await steam.discover_public(limit=args.limit, sort=args.sort)
                mode = "public_limited"
            else:
                ids = await steam.query_files(limit=args.limit, sort=args.sort)
                mode = "api"
        if not ids:
            return {"imported": 0, "mode": mode, "warnings": ["来源未返回可导入条目。"]}
        result = await sync_ids(session_factory, steam, ids, mode=mode)
        # Explicitly refresh the current daily view after a successful source synchronization.
        with session_factory.begin() as session:
            build_digest(session, refresh=True)
        return result
    finally:
        await steam.aclose()


def main():
    parser = argparse.ArgumentParser(description="ModSage source and knowledge operations")
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser(
        "preflight", help="Check local configuration, catalog and budgets without network calls"
    )
    check = subs.add_parser(
        "provider-check",
        help="Explicitly verify a small real-provider sample without changing the catalog",
    )
    check.add_argument("--scope", choices=["llm", "embedding", "steam", "all"], default="llm")
    check.add_argument(
        "--live", action="store_true", help="Allow the bounded external calls shown in the report"
    )
    check.add_argument(
        "--mod-id", help="Use a specific already imported Workshop entry as the real source sample"
    )
    check.add_argument(
        "--query", help="Optional recommendation query, 2..1000 characters; omitted from the report"
    )
    usage = subs.add_parser(
        "usage", help="Inspect bounded provider attempt and reported-token history offline"
    )
    usage.add_argument("--limit", type=int, default=20, choices=range(1, 101), metavar="1..100")
    recommendation_worker = subs.add_parser(
        "recommendation-worker", help="Run durable recommendation jobs with lease recovery"
    )
    recommendation_worker.add_argument(
        "--once", action="store_true", help="Process at most one queued or expired job, then exit"
    )
    subs.add_parser(
        "embedding-status", help="Inspect current provider/model source-aware vector coverage"
    )
    embed = subs.add_parser(
        "embed", help="Explicitly backfill a bounded batch of source embeddings"
    )
    embed.add_argument("--limit", type=int, default=20, choices=range(1, 201), metavar="1..200")
    embed.add_argument("--batch-size", type=int, default=8, choices=range(1, 17), metavar="1..16")
    subs.add_parser("init-db", help="Initialize or safely upgrade a supported database schema")
    subs.add_parser("db-upgrade", help="Apply the versioned database migration under a lock")
    subs.add_parser(
        "db-status", help="Inspect database revision and structure without modifying it"
    )
    quality = subs.add_parser(
        "catalog-quality", help="Read catalog coverage and freshness without migration or network"
    )
    quality.add_argument("--stale-after-hours", type=int, default=168)
    quality.add_argument("--minimum-records", type=int, default=1)
    quality.add_argument(
        "--strict",
        action="store_true",
        help="Return nonzero for quality warnings as well as errors",
    )
    backup = subs.add_parser("backup-db", help="Verify a SQLite backup written only to a NEW path")
    backup.add_argument(
        "--output", required=True, help="New backup file; existing paths are refused"
    )
    restore = subs.add_parser(
        "restore-db",
        help="Restore a SQLite backup into a NEW file; never overwrite a live database",
    )
    restore.add_argument(
        "--input", required=True, help="Existing SQLite backup to verify and restore"
    )
    restore.add_argument(
        "--output", required=True, help="New restored file; existing paths are refused"
    )
    enqueue = subs.add_parser("enqueue-refresh", help="Queue one persistent daily-style refresh")
    enqueue.add_argument(
        "--key", help="Reuse an idempotency key to return the same job; default: a new UUID"
    )
    enqueue.add_argument(
        "--source", choices=["api", "public"], help="Override MODSAGE_REFRESH_SOURCE for this task"
    )
    worker = subs.add_parser(
        "worker", help="Run the lease-based refresh worker and optional daily scheduler"
    )
    worker.add_argument(
        "--once",
        action="store_true",
        help="Enqueue today's due task if enabled, then process at most one task",
    )
    jobs = subs.add_parser("jobs", help="Show bounded job history and scheduling/worker status")
    jobs.add_argument("--limit", type=int, default=20, choices=range(1, 101), metavar="1..100")
    sync = subs.add_parser("sync", help="Fetch and import explicit Workshop IDs")
    sync.add_argument("--ids", nargs="+", required=True)
    collection = subs.add_parser("collection", help="Import a public collection by ID")
    collection.add_argument("--id", required=True)
    discover = subs.add_parser("discover", help="Discover and import Workshop entries")
    discover.add_argument("--limit", type=int, default=50, choices=range(1, 501), metavar="1..500")
    discover.add_argument("--sort", choices=["updated", "newest", "popular"], default="updated")
    discover.add_argument(
        "--public",
        action="store_true",
        help="Opt into limited public-page discovery; not complete API coverage",
    )
    digest = subs.add_parser("digest", help="Build the persistent Asia/Shanghai daily issue")
    digest.add_argument("--refresh", action="store_true")
    enrich = subs.add_parser(
        "enrich", help="Generate source-supported Chinese introductions using the configured model"
    )
    enrich.add_argument("--limit", type=int, default=10, choices=range(1, 101), metavar="1..100")
    args = parser.parse_args()
    if args.command == "discover" and args.public and args.limit > 100:
        parser.error("Public discovery is bounded to at most 100 entries per operation.")
    if args.command == "catalog-quality" and (
        not 1 <= args.stale_after_hours <= 87600 or not 1 <= args.minimum_records <= 1000000
    ):
        parser.error("Use stale-after-hours 1..87600 and minimum-records 1..1000000.")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("modsage.jobs").setLevel(logging.INFO)
    logging.getLogger("modsage.recommendation_jobs").setLevel(logging.INFO)
    engine = None
    try:
        if args.command == "restore-db":
            from modsage.backups import restore_sqlite

            # Restoring an offline file does not require valid provider settings or a live DB.
            result = restore_sqlite(args.input, args.output)
        else:
            settings = get_settings()
            if args.command == "backup-db":
                from modsage.backups import backup_sqlite

                # Back up before migration: never run init_database against the source here.
                result = backup_sqlite(settings.database_url, args.output)
            elif args.command == "catalog-quality":
                from modsage.catalog_quality_cli import inspect_catalog_quality

                result = inspect_catalog_quality(
                    settings.database_url,
                    stale_after_hours=args.stale_after_hours,
                    minimum_records=args.minimum_records,
                )
            elif args.command == "db-status":
                # Unlike make_database, this does not create SQLite parent directories.
                engine = create_engine(settings.database_url)
                result = {
                    "kind": "database_schema",
                    **schema_status(engine),
                    "external_provider_calls": 0,
                }
            else:
                engine, session_factory = make_database(settings.database_url)
                migration = init_database(engine)
                result = asyncio.run(execute(args, settings, session_factory))
                if args.command in {"init-db", "db-upgrade"}:
                    result["migration_action"] = migration.get("action")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "db-status" and result.get("status") != "current":
            return 1
        if args.command == "catalog-quality" and args.strict and result.get("status") != "passed":
            return 1
        if result.get("errors") or result.get("status") in {
            "partial",
            "failed",
            "blocked",
            "retry_wait",
            "lease_lost",
        }:
            return 1
        return 0
    except Exception as exc:
        from pydantic import ValidationError

        from modsage.backups import BackupError
        from modsage.database import SchemaMigrationError
        from modsage.embeddings import EmbeddingUnavailable
        from modsage.llm import ModelUnavailable
        from modsage.sources.steam import SteamConfigurationError

        error_code = None
        if isinstance(exc, (SchemaMigrationError, BackupError)):
            error_code = exc.code
            hint = (
                "数据库检查或备份恢复未通过；没有覆盖已有目标文件。"
                "请按错误码和运行手册核对结构、版本、文件路径与权限。"
            )
        elif isinstance(exc, ValidationError):
            hint = "配置校验失败；请检查环境变量类型、范围和必填项。出于保密，不输出原始配置值。"
        elif isinstance(exc, EmbeddingUnavailable):
            hint = "请配置 MODSAGE_EMBEDDING_API_KEY、MODSAGE_EMBEDDING_BASE_URL、MODSAGE_EMBEDDING_MODEL；向量回填不会自动借用对话模型配置。"
        elif isinstance(exc, SteamConfigurationError):
            hint = "官方发现需要 MODSAGE_STEAM_API_KEY；也可显式 --public 使用有限公开目录。"
        elif isinstance(exc, ModelUnavailable):
            hint = "请检查 MODSAGE_LLM_API_KEY、MODSAGE_LLM_MODEL 及模型服务可用性。"
        else:
            hint = "操作失败；既有目录不会被空响应替换。请检查输入与来源可用性。"
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error_type": type(exc).__name__,
                    "error_code": error_code,
                    "message": hint,
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
