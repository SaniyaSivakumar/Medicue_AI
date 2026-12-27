from datetime import datetime, timedelta, timezone
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import CommunityProgram
from app.services.event_discovery.tn_districts import (
    TAMIL_NADU_DISTRICTS,
    TN_DISTRICT_NAMES,
    infer_tn_district_from_text,
    normalize_tn_district,
)


def test_canonical_38_tamil_nadu_districts():
    assert len(TAMIL_NADU_DISTRICTS) == 38
    assert len(set(TN_DISTRICT_NAMES)) == 38
    assert len({d.nic_slug for d in TAMIL_NADU_DISTRICTS}) == 38


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Coimbatore", "Coimbatore"),
        ("coimbatore district", "Coimbatore"),
        ("Kovai", "Coimbatore"),
        ("Tuticorin", "Thoothukudi"),
        ("Trichy", "Tiruchirappalli"),
        ("Ooty", "Nilgiris"),
        ("Kanchipuram", "Kancheepuram"),
        ("Nagercoil", "Kanyakumari"),
        ("Mayiladuthurai", "Mayiladuthurai"),
        ("UnknownPlace", None),
    ],
)
def test_normalize_tn_district(raw, expected):
    assert normalize_tn_district(raw) == expected


def test_infer_tn_district_from_text():
    assert infer_tn_district_from_text("Government Hospital, Madurai") == "Madurai"
    assert infer_tn_district_from_text(None, "PHC near Trichy bus stand") == "Tiruchirappalli"
    assert infer_tn_district_from_text("New Delhi") is None


@pytest.mark.asyncio
async def test_patient_camps_district_filter(client: AsyncClient, db_session: AsyncSession):
    reg = await client.post(
        "/patient/auth/register",
        json={
            "fullName": "District Filter Patient",
            "email": "district.filter@example.com",
            "phone": "+919000000099",
            "password": "Password123",
            "confirmPassword": "Password123",
        },
    )
    assert reg.status_code == 201

    now = datetime.now(timezone.utc)
    programs = [
        CommunityProgram(
            id=uuid.uuid4(),
            title="Madurai General Eye Camp",
            program_type="medical_camp",
            organizer="District Health Office Madurai",
            description="Free screening camp.",
            location="Madurai, Tamil Nadu",
            district="Madurai",
            city="Madurai",
            state="Tamil Nadu",
            starts_at=now + timedelta(days=5),
            ends_at=now + timedelta(days=5, hours=4),
            status="upcoming",
            trust_level="official_government",
        ),
        CommunityProgram(
            id=uuid.uuid4(),
            title="Trichy Dental Outreach Camp",
            program_type="medical_camp",
            organizer="Government Hospital",
            description="Free dental camp.",
            location="Trichy, Tamil Nadu",
            district=None,
            city="Trichy",
            state="Tamil Nadu",
            starts_at=now + timedelta(days=6),
            ends_at=now + timedelta(days=6, hours=4),
            status="upcoming",
            trust_level="official_government",
        ),
    ]
    db_session.add_all(programs)
    await db_session.commit()

    # Exact district column match
    r_madurai = await client.get("/patient/community/camps", params={"district": "Madurai"})
    assert r_madurai.status_code == 200
    data_m = r_madurai.json()
    assert [p["title"] for p in data_m] == ["Madurai General Eye Camp"]
    assert data_m[0]["district"] == "Madurai"

    # Canonical alias match against row with district=None (inferred from city="Trichy")
    r_trichy = await client.get("/patient/community/camps", params={"district": "Tiruchirappalli"})
    assert r_trichy.status_code == 200
    data_t = r_trichy.json()
    assert [p["title"] for p in data_t] == ["Trichy Dental Outreach Camp"]
    assert data_t[0]["district"] == "Tiruchirappalli"

    # Alias query param matches canonical
    r_alias = await client.get("/patient/community/camps", params={"district": "Trichy"})
    assert r_alias.status_code == 200
    assert len(r_alias.json()) == 1

    # Non-matching district returns empty list
    r_salem = await client.get("/patient/community/camps", params={"district": "Salem"})
    assert r_salem.status_code == 200
    assert r_salem.json() == []
