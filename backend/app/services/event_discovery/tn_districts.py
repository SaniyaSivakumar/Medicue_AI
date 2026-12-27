"""Canonical registry of all 38 districts of Tamil Nadu and normalization helpers."""

from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class TamilNaduDistrict:
    name: str
    nic_slug: str
    aliases: tuple[str, ...] = ()

    @property
    def nic_domain(self) -> str:
        return f"{self.nic_slug}.nic.in"

    @property
    def announcements_url(self) -> str:
        return f"https://{self.nic_slug}.nic.in/notice_category/announcements/"


# All 38 official districts of Tamil Nadu (alphabetical order)
TAMIL_NADU_DISTRICTS: tuple[TamilNaduDistrict, ...] = (
    TamilNaduDistrict("Ariyalur", "ariyalur"),
    TamilNaduDistrict("Chengalpattu", "chengalpattu"),
    TamilNaduDistrict("Chennai", "chennai"),
    TamilNaduDistrict("Coimbatore", "coimbatore", ("kovai",)),
    TamilNaduDistrict("Cuddalore", "cuddalore"),
    TamilNaduDistrict("Dharmapuri", "dharmapuri"),
    TamilNaduDistrict("Dindigul", "dindigul"),
    TamilNaduDistrict("Erode", "erode"),
    TamilNaduDistrict("Kallakurichi", "kallakurichi"),
    TamilNaduDistrict("Kancheepuram", "kancheepuram", ("kanchipuram",)),
    TamilNaduDistrict("Kanyakumari", "kanniyakumari", ("kanniyakumari", "nagercoil")),
    TamilNaduDistrict("Karur", "karur"),
    TamilNaduDistrict("Krishnagiri", "krishnagiri"),
    TamilNaduDistrict("Madurai", "madurai"),
    TamilNaduDistrict("Mayiladuthurai", "mayiladuthurai"),
    TamilNaduDistrict("Nagapattinam", "nagapattinam"),
    TamilNaduDistrict("Namakkal", "namakkal"),
    TamilNaduDistrict("Nilgiris", "nilgiris", ("the nilgiris", "ooty", "udhagamandalam")),
    TamilNaduDistrict("Perambalur", "perambalur"),
    TamilNaduDistrict("Pudukkottai", "pudukkottai"),
    TamilNaduDistrict("Ramanathapuram", "ramanathapuram", ("ramnad",)),
    TamilNaduDistrict("Ranipet", "ranipet", ("ranipettai",)),
    TamilNaduDistrict("Salem", "salem"),
    TamilNaduDistrict("Sivaganga", "sivaganga", ("sivagangai",)),
    TamilNaduDistrict("Tenkasi", "tenkasi"),
    TamilNaduDistrict("Thanjavur", "thanjavur", ("tanjore",)),
    TamilNaduDistrict("Theni", "theni"),
    TamilNaduDistrict("Thoothukudi", "thoothukudi", ("tuticorin",)),
    TamilNaduDistrict("Tiruchirappalli", "tiruchirappalli", ("trichy", "tiruchy")),
    TamilNaduDistrict("Tirunelveli", "tirunelveli", ("nellai",)),
    TamilNaduDistrict("Tirupathur", "tirupathur", ("tirupattur",)),
    TamilNaduDistrict("Tiruppur", "tiruppur", ("tirupur",)),
    TamilNaduDistrict("Tiruvallur", "tiruvallur", ("thiruvallur",)),
    TamilNaduDistrict("Tiruvannamalai", "tiruvannamalai", ("thiruvannamalai",)),
    TamilNaduDistrict("Tiruvarur", "tiruvarur", ("thiruvarur",)),
    TamilNaduDistrict("Vellore", "vellore"),
    TamilNaduDistrict("Viluppuram", "viluppuram", ("villupuram",)),
    TamilNaduDistrict("Virudhunagar", "virudhunagar"),
)

TN_DISTRICT_NAMES: tuple[str, ...] = tuple(d.name for d in TAMIL_NADU_DISTRICTS)

_ALIAS_TO_DISTRICT: dict[str, str] = {}
for _d in TAMIL_NADU_DISTRICTS:
    _ALIAS_TO_DISTRICT[_d.name.lower()] = _d.name
    _ALIAS_TO_DISTRICT[_d.nic_slug.lower()] = _d.name
    for _alias in _d.aliases:
        _ALIAS_TO_DISTRICT[_alias.lower()] = _d.name


def normalize_tn_district(value: str | None) -> str | None:
    """Map an exact district name, NIC slug, or known alias to its canonical TN district."""
    if not value:
        return None
    cleaned = re.sub(r"\s+", " ", value).strip().lower()
    cleaned = re.sub(r"\s+district$", "", cleaned)
    return _ALIAS_TO_DISTRICT.get(cleaned)


def infer_tn_district_from_text(*values: str | None) -> str | None:
    """Infer a canonical Tamil Nadu district from city, venue, or location text."""
    for raw in values:
        if not raw:
            continue
        direct = normalize_tn_district(raw)
        if direct:
            return direct
        lower = raw.lower()
        for key, canonical in _ALIAS_TO_DISTRICT.items():
            if re.search(rf"\b{re.escape(key)}\b", lower):
                return canonical
    return None
