from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import (
    CommunityProgram,
    EventCollectionRun,
    EventSource,
    EventSourceLink,
)
from app.services.event_discovery.collector import collect_source_events
from scripts import sync_events


def test_classify_error_category_is_generic():
    assert sync_events.classify_error_category("ConnectError", "host=secret.db") == "connection_error"
    assert sync_events.classify_error_category("TimeoutException", "") == "timeout"
    assert sync_events.classify_error_category("HTTPStatusError", "403 Forbidden") == "http_status_error"
    assert sync_events.classify_error_category("InvalidPasswordError", "pw=nope") == "database_auth_error"
    assert sync_events.classify_error_category("UnsafeUrlError", "blocked") == "unsafe_url"
    assert sync_events.classify_error_category("TypeError", "connect() got an unexpected keyword argument 'sslmode'") == "invalid_url_parameter"
    assert sync_events.classify_error_category("gaierror", "Name or service not known") == "dns_resolution_error"
    assert sync_events.classify_error_category("SSLError", "certificate verify failed") == "ssl_error"
    assert sync_events.classify_error_category("ConnectionRefusedError", "refused") == "connection_refused"
    assert sync_events.classify_error_category("WeirdError", "opaque") == "unexpected_error"


@pytest.mark.asyncio
async def test_cli_sync_success_summary_and_exit_zero(monkeypatch, capsys):
    fake_run = EventCollectionRun(
        id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
        status="success",
        events_found=3,
        events_created=2,
        events_updated=1,
        events_skipped=0,
    )

    async def fake_collect(db, *, bypass_cache=False):
        return [fake_run]

    async def fake_dispose():
        pass

    monkeypatch.setattr(sync_events, "collect_all_enabled_sources", fake_collect)
    monkeypatch.setattr(sync_events, "engine", SimpleNamespace(dispose=fake_dispose))

    code = await sync_events.run_sync()
    assert code == 0
    out = capsys.readouterr().out
    assert "sources_checked=1" in out
    assert "found=3" in out
    assert "created=2" in out
    assert "updated=1" in out
    assert "skipped=0" in out
    assert "errors=0" in out


@pytest.mark.asyncio
async def test_cli_sync_source_failure_returns_nonzero_without_leaking_details(monkeypatch, capsys):
    failed_run = EventCollectionRun(
        id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
        status="failed",
        events_found=0,
        events_created=0,
        events_updated=0,
        events_skipped=0,
        error_message="HTTPStatusError: 403 Forbidden Authorization: Bearer secret-tok-123",
    )

    async def fake_collect(db, *, bypass_cache=False):
        return [failed_run]

    async def fake_dispose():
        pass

    monkeypatch.setattr(sync_events, "collect_all_enabled_sources", fake_collect)
    monkeypatch.setattr(sync_events, "engine", SimpleNamespace(dispose=fake_dispose))

    code = await sync_events.run_sync()
    assert code == 1
    captured = capsys.readouterr()
    assert "errors=1" in captured.out
    assert "category=http_status_error" in captured.err
    assert "secret-tok-123" not in captured.err
    assert "Bearer" not in captured.err
    assert "Authorization" not in captured.err


@pytest.mark.asyncio
async def test_cli_sync_db_failure_hides_raw_exception_and_credentials(monkeypatch, capsys):
    async def failing_collect(db, *, bypass_cache=False):
        raise RuntimeError(
            "Cannot connect to postgresql+asyncpg://user:TopSecret99@private.supabase.internal:5432/medicue"
        )

    async def fake_dispose():
        pass

    monkeypatch.setattr(sync_events, "collect_all_enabled_sources", failing_collect)
    monkeypatch.setattr(sync_events, "engine", SimpleNamespace(dispose=fake_dispose))

    code = await sync_events.run_sync()
    assert code == 1
    err = capsys.readouterr().err
    assert "category=connection_error" in err
    assert "TopSecret99" not in err
    assert "private.supabase.internal" not in err
    assert "postgresql+asyncpg" not in err


@pytest.mark.asyncio
async def test_full_collect_source_events_two_runs_idempotent(db_session: AsyncSession):
    source = EventSource(
        id=uuid.uuid4(),
        name="Test Public RSS Health Feed",
        base_url="https://nhm.tn.gov.in/feed/",
        source_category="state_health_department",
        geographic_coverage="Tamil Nadu",
        source_type="government",
        collection_method="rss",
        allowed_domains=["nhm.tn.gov.in"],
        enabled=True,
        trust_level="official_government",
        robots_status="allowed",
    )
    db_session.add(source)
    await db_session.commit()

    future_date = (datetime.now(timezone.utc) + timedelta(days=10)).strftime("%d %B %Y")
    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>NHM Tamil Nadu</title>
        <item>
          <title>Free Eye Screening Camp Madurai - {future_date}</title>
          <link>https://nhm.tn.gov.in/events/eye-camp-madurai-1</link>
          <description>Free eye screening camp organized by District Health Office Madurai, Tamil Nadu on {future_date}.</description>
          <guid>nhm-eye-camp-madurai-1</guid>
        </item>
      </channel>
    </rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=rss_xml, headers={"content-type": "application/rss+xml"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        run1 = await collect_source_events(db_session, source, client=mock_client)
        run2 = await collect_source_events(db_session, source, client=mock_client)

    assert run1.status == "success"
    assert run1.events_found == 1
    assert run1.events_created == 1

    assert run2.status == "success"
    assert run2.events_found == 1
    assert run2.events_created == 0
    assert run2.events_skipped == 1

    programs = (await db_session.execute(select(CommunityProgram))).scalars().all()
    links = (await db_session.execute(select(EventSourceLink))).scalars().all()
    runs = (await db_session.execute(select(EventCollectionRun))).scalars().all()

    assert len(programs) == 1
    assert programs[0].district == "Madurai"
    assert len(links) == 1
    assert len(runs) == 2


@pytest.mark.asyncio
async def test_cli_sync_cleanup_failure_after_success_returns_nonzero(monkeypatch, capsys):
    fake_run = EventCollectionRun(
        id=uuid.uuid4(),
        source_id=uuid.uuid4(),
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
        status="success",
        events_found=2,
        events_created=1,
        events_updated=1,
        events_skipped=0,
    )

    async def fake_collect(db, *, bypass_cache=False):
        return [fake_run]

    async def failing_dispose():
        raise RuntimeError("close failed for postgresql+asyncpg://u:CleanupSecret@db.internal/app")

    monkeypatch.setattr(sync_events, "collect_all_enabled_sources", fake_collect)
    monkeypatch.setattr(sync_events, "engine", SimpleNamespace(dispose=failing_dispose))

    code = await sync_events.run_sync()
    assert code == 1
    captured = capsys.readouterr()
    assert "sources_checked=1" in captured.out
    assert "Event sync cleanup failed (category=database_error)" in captured.err
    assert "CleanupSecret" not in captured.err
    assert "db.internal" not in captured.err
    assert "postgresql+asyncpg" not in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.asyncio
async def test_cli_sync_collection_and_cleanup_failure_preserves_original_category(monkeypatch, capsys):
    async def failing_collect(db, *, bypass_cache=False):
        raise RuntimeError("ConnectError: host=private.db pw=CollSecret")

    async def failing_dispose():
        raise TimeoutError("timeout closing postgresql+asyncpg://u:DispSecret@db.internal/app")

    monkeypatch.setattr(sync_events, "collect_all_enabled_sources", failing_collect)
    monkeypatch.setattr(sync_events, "engine", SimpleNamespace(dispose=failing_dispose))

    code = await sync_events.run_sync()
    assert code == 1
    err = capsys.readouterr().err
    assert "Event sync failed (category=connection_error)" in err
    assert "Event sync cleanup failed (category=timeout)" in err
    assert "CollSecret" not in err
    assert "DispSecret" not in err
    assert "private.db" not in err
    assert "db.internal" not in err
    assert "Traceback" not in err
