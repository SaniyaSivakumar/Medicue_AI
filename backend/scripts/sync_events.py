"""Idempotent CLI wrapper for MediCue AI public healthcare event synchronization.

Usage (from the backend/ directory):
    python -m scripts.sync_events
    python scripts/sync_events.py --bypass-cache

Reuses the existing event discovery registry, collector, database config,
and audit tables (event_sources, event_collection_runs). Never prints raw
exceptions, database URLs, hostnames, headers, passwords, API keys, or tokens.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Allow direct invocation as `python scripts/sync_events.py` from backend/
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.database import AsyncSessionLocal, engine
from app.services.event_discovery.collector import collect_all_enabled_sources


def classify_error_category(error_type: str, message: str = "") -> str:
    """Return a safe, generic error category without exposing raw details."""
    t = (error_type or "").lower()
    m = (message or "").lower()
    combined = f"{t} {m}"

    if "unexpected keyword" in m or "sslmode" in m:
        return "invalid_url_parameter"
    if "timeout" in combined:
        return "timeout"
    if "unsafeurl" in combined or "redirect" in combined or "ssrf" in combined:
        return "unsafe_url"
    if "httpstatus" in combined or "403" in m or "404" in m or "401" in m or "500" in m:
        return "http_status_error"
    if "invalidpassword" in combined or "authentication" in combined or "permission" in combined:
        return "database_auth_error"
    if "gaierror" in combined or "name or service not known" in m or "nodename nor servname" in m:
        return "dns_resolution_error"
    if "sslerror" in combined or "certificate" in m:
        return "ssl_error"
    if "connectionrefused" in combined:
        return "connection_refused"
    if "connect" in combined or "dns" in combined or "transport" in combined:
        return "connection_error"
    if "sqlalchemy" in combined or "asyncpg" in combined or "integrity" in combined or "operationalerror" in combined:
        return "database_error"
    return "unexpected_error"


async def run_sync(*, bypass_cache: bool = False) -> int:
    """Execute sync across already-enabled sources only and print a concise summary."""
    runs = []
    collection_failed = False
    cleanup_failed = False

    try:
        async with AsyncSessionLocal() as db:
            runs = await collect_all_enabled_sources(db, bypass_cache=bypass_cache)
    except Exception as exc:
        collection_failed = True
        category = classify_error_category(type(exc).__name__, str(exc))
        print(
            f"Event sync failed (category={category})",
            file=sys.stderr,
        )
    finally:
        try:
            await engine.dispose()
        except Exception as cleanup_exc:
            cleanup_failed = True
            cleanup_category = classify_error_category(
                type(cleanup_exc).__name__, str(cleanup_exc)
            )
            print(
                f"Event sync cleanup failed (category={cleanup_category})",
                file=sys.stderr,
            )

    if collection_failed:
        return 1

    sources_checked = len(runs)
    found = sum(r.events_found for r in runs)
    created = sum(r.events_created for r in runs)
    updated = sum(r.events_updated for r in runs)
    skipped = sum(r.events_skipped for r in runs)
    errors = sum(1 for r in runs if r.status == "failed")

    print(
        f"Event sync summary: sources_checked={sources_checked} "
        f"found={found} created={created} updated={updated} "
        f"skipped={skipped} errors={errors}"
    )

    if errors:
        for r in runs:
            if r.status == "failed":
                err_prefix = (r.error_message or "").split(":", 1)[0]
                category = classify_error_category(err_prefix, r.error_message or "")
                print(
                    f"  source_failed source_id={r.source_id} category={category}",
                    file=sys.stderr,
                )
        return 1

    if cleanup_failed:
        return 1

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Synchronize already-enabled public healthcare event sources."
    )
    parser.add_argument(
        "--bypass-cache",
        action="store_true",
        help="Ignore stored ETag / Last-Modified headers for this run.",
    )
    args = parser.parse_args(argv)
    return asyncio.run(run_sync(bypass_cache=args.bypass_cache))


if __name__ == "__main__":
    raise SystemExit(main())
