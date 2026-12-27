from datetime import datetime, timedelta, timezone
import uuid
from zoneinfo import ZoneInfo

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import CommunityProgram, EventSource
from app.services.event_discovery.classifier import (
    classify_event,
    detect_cancellation,
    detect_postponement,
    is_tentative_schedule,
)
from app.services.event_discovery.collector import (
    _merge_or_create_event,
    collect_source_events,
    expire_past_events,
)
from app.services.event_discovery.extractors import DiscoveredEvent
from app.services.event_discovery.security import evaluate_robots_txt

IST = ZoneInfo("Asia/Kolkata")


def _make_source(name: str = "Coimbatore District Announcements (NIC)") -> EventSource:
    return EventSource(
        id=uuid.uuid4(),
        name=name,
        base_url="https://coimbatore.nic.in/notice_category/announcements/",
        source_category="district_government",
        geographic_coverage="Coimbatore, Tamil Nadu",
        source_type="government",
        collection_method="html",
        allowed_domains=["coimbatore.nic.in"],
        enabled=True,
        trust_level="official_government",
        robots_status="allowed",
    )


@pytest.mark.parametrize(
    "title",
    [
        "Staff Nurse Recruitment – List of Selected Candidates – District Health Society, Coimbatore",
        "Applications are invited for vacant posts in Government Medical College Hospital",
        "Walk-in Interview for Medical Officer under NHM",
        "E-Tender notice for procurement of hospital equipment",
        "Special Veterinary Health Awareness Camp – 2026-2027",
        "Animal husbandry livestock health camp",
        "General Road Safety Notice",
    ],
)
def test_excludes_recruitment_tenders_veterinary_and_unrelated(title):
    assert classify_event(title) is None


def test_accepts_genuine_human_health_camp():
    assert classify_event("Free Medical Check-up Camp, Coimbatore") == "medical_camp"
    assert classify_event("Voluntary Blood Donation Camp, Madurai") == "medical_camp"
    assert classify_event("CPR Training Workshop") == "health_workshop"


def test_robots_txt_distinguishes_204_from_explicit_allow():
    r204 = evaluate_robots_txt(204, "", "https://coimbatore.nic.in/notice_category/announcements/")
    assert r204.status == "no_content_unrestricted"
    assert r204.allowed is True
    assert "not an explicit allow" in r204.interpretation.lower()

    r200_allow = evaluate_robots_txt(
        200,
        "User-agent: *\nAllow: /\n",
        "https://icmr.gov.in/workshops-conferences-seminars",
    )
    assert r200_allow.status == "allowed"
    assert r200_allow.allowed is True

    r200_disallow = evaluate_robots_txt(
        200,
        "User-agent: *\nDisallow: /notice_category/\n",
        "https://example.nic.in/notice_category/announcements/",
    )
    assert r200_disallow.status == "disallowed"
    assert r200_disallow.allowed is False

    r404 = evaluate_robots_txt(404, "", "https://example.edu/events/")
    assert r404.status == "not_found_unrestricted"
    assert r404.allowed is True

    r403 = evaluate_robots_txt(403, "", "https://mohfw.gov.in/")
    assert r403.status == "restricted"
    assert r403.allowed is False


def test_status_signal_helpers():
    assert detect_cancellation("Blood Donation Camp Cancelled due to rain") is True
    assert detect_postponement("Health Workshop postponed; new date will be announced") is True
    assert is_tentative_schedule("Voluntary Blood Donation Camp Tentative Schedule – Dec 2026 to Mar 2027") is True
    assert is_tentative_schedule("Free Eye Screening Camp – 15 January 2027") is False


@pytest.mark.asyncio
async def test_tentative_missing_date_and_unverified_exclusion(
    client: AsyncClient, db_session: AsyncSession
):
    source = _make_source()
    db_session.add(source)
    await db_session.flush()
    now = datetime.now(timezone.utc)

    # Missing date -> skipped (no fabricated date)
    missing_date = DiscoveredEvent(
        title="Free Eye Screening Camp",
        organizer="District Health Society",
        description="Community eye camp.",
        starts_at=None,
        ends_at=None,
        location="Coimbatore, Tamil Nadu",
        source_url="https://coimbatore.nic.in/eye-camp-nodate",
    )
    assert await _merge_or_create_event(db_session, source, missing_date, now=now) == "skipped"

    # Tentative schedule -> needs_verification (not published as confirmed)
    tentative = DiscoveredEvent(
        title="Voluntary Blood Donation Camp Tentative Schedule",
        organizer="District Health Society, Coimbatore",
        description="Tentative schedule for upcoming months.",
        starts_at=now + timedelta(days=5),
        ends_at=now + timedelta(days=30),
        location="Coimbatore, Tamil Nadu",
        source_url="https://coimbatore.nic.in/blood-tentative",
    )
    assert await _merge_or_create_event(db_session, source, tentative, now=now) == "created"

    # Missing explicit organizer -> needs_verification
    no_org = DiscoveredEvent(
        title="Free Cardiac Health Camp",
        organizer="",
        description="Heart checkup camp.",
        starts_at=now + timedelta(days=7),
        ends_at=now + timedelta(days=7, hours=4),
        location="Coimbatore, Tamil Nadu",
        source_url="https://coimbatore.nic.in/cardiac-noorg",
    )
    assert await _merge_or_create_event(db_session, source, no_org, now=now) == "created"

    # Confirmed official event
    confirmed = DiscoveredEvent(
        title="Free Diabetes Screening Camp Coimbatore",
        organizer="District Health Office, Coimbatore",
        description="Free diabetes screening camp.",
        starts_at=now + timedelta(days=10),
        ends_at=now + timedelta(days=10, hours=4),
        location="GH Coimbatore, Tamil Nadu",
        source_url="https://coimbatore.nic.in/diabetes-confirmed",
    )
    assert await _merge_or_create_event(db_session, source, confirmed, now=now) == "created"
    await db_session.commit()

    # Patient login & verify only the confirmed event appears in confirmed listing
    await client.post(
        "/patient/auth/register",
        json={
            "fullName": "Phase Three Patient",
            "email": "phase3@example.com",
            "phone": "+919000000088",
            "password": "Password123",
            "confirmPassword": "Password123",
        },
    )
    res = await client.get("/patient/community/camps")
    assert res.status_code == 200
    titles = [p["title"] for p in res.json()]
    assert titles == ["Free Diabetes Screening Camp Coimbatore"]


@pytest.mark.asyncio
async def test_cancellation_and_postponement_preserve_records(db_session: AsyncSession):
    source = _make_source()
    db_session.add(source)
    await db_session.flush()
    now = datetime.now(timezone.utc)
    start = now + timedelta(days=8)

    base_ev = DiscoveredEvent(
        title="Madurai Eye Screening Camp",
        organizer="Government Hospital Madurai",
        description="Free eye screening.",
        starts_at=start,
        ends_at=start + timedelta(hours=5),
        location="Madurai, Tamil Nadu",
        source_url="https://coimbatore.nic.in/madurai-eye",
    )
    assert await _merge_or_create_event(db_session, source, base_ev, now=now) == "created"

    # Postponement moves event to needs_verification without deleting
    postponed_ev = DiscoveredEvent(
        title="Madurai Eye Screening Camp",
        organizer="Government Hospital Madurai",
        description="Event postponed; new date will be announced.",
        starts_at=start,
        ends_at=start + timedelta(hours=5),
        location="Madurai, Tamil Nadu",
        source_url="https://coimbatore.nic.in/madurai-eye",
    )
    assert await _merge_or_create_event(db_session, source, postponed_ev, now=now) == "updated"
    await db_session.commit()

    row = (await db_session.execute(select(CommunityProgram))).scalar_one()
    assert row.status == "needs_verification"
    assert row.trust_level == "needs_verification"

    # Explicit cancellation marks status=cancelled and preserves row
    cancelled_ev = DiscoveredEvent(
        title="Madurai Eye Screening Camp",
        organizer="Government Hospital Madurai",
        description="This camp is cancelled due to heavy rain.",
        starts_at=start,
        ends_at=start + timedelta(hours=5),
        location="Madurai, Tamil Nadu",
        source_url="https://coimbatore.nic.in/madurai-eye",
    )
    assert await _merge_or_create_event(db_session, source, cancelled_ev, now=now) == "updated"
    await db_session.commit()

    row_after = (await db_session.execute(select(CommunityProgram))).scalar_one()
    assert row_after.status == "cancelled"


@pytest.mark.asyncio
async def test_expire_past_events_respects_timezones_and_preserves_rows(db_session: AsyncSession):
    now_ist = datetime(2027, 1, 10, 12, 0, tzinfo=IST)
    now_utc = now_ist.astimezone(timezone.utc)

    past = CommunityProgram(
        id=uuid.uuid4(),
        title="Past IST Camp",
        program_type="medical_camp",
        organizer="GH",
        description="Past",
        location="Chennai, Tamil Nadu",
        starts_at=datetime(2027, 1, 10, 8, 0, tzinfo=IST).astimezone(timezone.utc),
        ends_at=datetime(2027, 1, 10, 11, 0, tzinfo=IST).astimezone(timezone.utc),
        status="upcoming",
    )
    future = CommunityProgram(
        id=uuid.uuid4(),
        title="Future IST Camp",
        program_type="medical_camp",
        organizer="GH",
        description="Future",
        location="Chennai, Tamil Nadu",
        starts_at=datetime(2027, 1, 10, 10, 0, tzinfo=IST).astimezone(timezone.utc),
        ends_at=datetime(2027, 1, 10, 14, 0, tzinfo=IST).astimezone(timezone.utc),
        status="ongoing",
    )
    cancelled = CommunityProgram(
        id=uuid.uuid4(),
        title="Cancelled Past Camp",
        program_type="medical_camp",
        organizer="GH",
        description="Cancelled",
        location="Chennai, Tamil Nadu",
        starts_at=datetime(2027, 1, 9, 8, 0, tzinfo=IST).astimezone(timezone.utc),
        ends_at=datetime(2027, 1, 9, 12, 0, tzinfo=IST).astimezone(timezone.utc),
        status="cancelled",
    )
    db_session.add_all([past, future, cancelled])
    await db_session.commit()

    count = await expire_past_events(db_session, now=now_utc)
    assert count == 1

    db_session.expire_all()
    by_title = {
        p.title: p.status
        for p in (await db_session.execute(select(CommunityProgram))).scalars().all()
    }
    assert by_title == {
        "Past IST Camp": "completed",
        "Future IST Camp": "ongoing",
        "Cancelled Past Camp": "cancelled",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [403, 404, 500])
async def test_temporary_source_failure_does_not_cancel_existing_events(
    db_session: AsyncSession, status_code: int
):
    source = _make_source()
    db_session.add(source)
    now = datetime.now(timezone.utc)
    existing = CommunityProgram(
        id=uuid.uuid4(),
        title="Existing Upcoming Blood Camp",
        program_type="medical_camp",
        organizer="District Health Office",
        description="Genuine camp.",
        location="Coimbatore, Tamil Nadu",
        starts_at=now + timedelta(days=5),
        ends_at=now + timedelta(days=5, hours=4),
        source_url=source.base_url,
        status="upcoming",
        trust_level="official_government",
    )
    db_session.add(existing)
    await db_session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=status_code)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        run = await collect_source_events(db_session, source, client=mock_client)

    assert run.status == "failed"
    persisted = (await db_session.execute(select(CommunityProgram))).scalar_one()
    assert persisted.status == "upcoming"
