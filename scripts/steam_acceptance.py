"""Explicit cloud/local Steam acceptance using only an environment key.

Does not read .env, application configuration, or an existing database. JSON on
stdout is safe to retain as a report; raw upstream responses are never exported.
"""

import argparse
import asyncio
import json
import os

from modsage.steam_acceptance import run_steam_acceptance


def main(argv=None):
    parser = argparse.ArgumentParser(description="Isolated, bounded Steam catalog acceptance")
    parser.add_argument("--live", action="store_true", help="Allow bounded real Steam requests")
    parser.add_argument("--limit", type=int, default=20, choices=range(1, 101), metavar="1..100")
    parser.add_argument("--sort", choices=["updated", "newest", "popular"], default="updated")
    args = parser.parse_args(argv)
    report = asyncio.run(
        run_steam_acceptance(
            api_key=os.environ.get("MODSAGE_STEAM_API_KEY", ""),
            live=args.live,
            limit=args.limit,
            sort=args.sort,
        )
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "succeeded" else 2 if report["status"] == "blocked" else 1


if __name__ == "__main__":
    raise SystemExit(main())
