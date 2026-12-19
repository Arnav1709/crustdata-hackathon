"""Vendor discovery: saved suppliers, then the 30-day cache, then Crustdata
(company search → one person search → concurrent phone lookups, saved as they arrive)."""

import json
import logging
import re
import threading
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import event as sa_event
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import categories, crustdata
from app import db as database
from app.config import settings
from app.db import utcnow
from app.events import emit
from app.models import KV, Event, Product, Shop, Vendor

log = logging.getLogger(__name__)

TARGET = 5
CACHE_DAYS = 30
RADII_KM = (30, 75)
COMPANY_LIMIT = 40
PEOPLE_LIMIT = 15
MAX_CONTACT_CALLS = 12  # contact enrich allows 15 requests/min
POOL = 5
SMALL_TEAMS = ["myself only", "2-10", "11-50"]
# Small distributors often list a generic industry rather than the category's exact one.
GENERIC_INDUSTRIES = {"Pharmaceutical Manufacturing": "Pharmaceuticals", "*": "Wholesale"}
COMPANY_SEARCH = "/company/search"
PERSON_SEARCH = "/person/search"
CONTACT_ENRICH = "/person/contact/enrich"
FIXTURE = Path(__file__).parent / "fixtures" / "demo_vendors.json"
COMPANY_FIELDS = [
    "crustdata_company_id",
    "basic_info.name",
    "basic_info.website",
    "basic_info.primary_domain",
    "basic_info.employee_count_range",
    "basic_info.professional_network_url",
    "locations.city",
    "locations.headquarters",
    "locations.street_address",
]
PERSON_FIELDS = [
    "crustdata_person_id",
    "basic_profile.name",
    "basic_profile.current_title",
    "experience.employment_details.current",
]
_TITLE_SCORES = [
    (re.compile(r"owner|proprietor|founder|partner|director|ceo|managing|chairman|\bmd\b"), 3),
    (re.compile(r"sales|business development|marketing|distribution"), 2),
    (re.compile(r"manager|head|incharge|in-charge"), 1),
]
_WA_ME = re.compile(r"wa\.me/\+?(\d{10,15})")

Progress = Callable[[str, dict], None]


@dataclass
class Result:
    vendors: list[Vendor]
    source: str  # cache / crustdata / demo / none
    radius_km: int | None = None
    error: str | None = None  # no_location / no_key / failed
    stats: dict = field(default_factory=dict)


def category_group(category: str) -> list[str]:
    """Slugs that share this category's industry keywords: one search serves all of them."""
    info = categories.CATEGORIES.get(category) or categories.CATEGORIES["other"]
    keywords = info["industry_keywords"]
    return sorted(s for s, c in categories.CATEGORIES.items() if c["industry_keywords"] == keywords)


def applicable(db: Session, shop: Shop, category: str) -> list[Vendor]:
    rows = db.scalars(select(Vendor).where(Vendor.shop_id == shop.id).order_by(Vendor.id))
    fresh_after = utcnow() - timedelta(days=CACHE_DAYS)
    out = []
    for v in rows:
        cats = v.categories or []
        if v.is_supplier and (not cats or category in cats):
            out.append(v)
        elif category in cats and (v.source != "crustdata" or _fresh(v, fresh_after)):
            out.append(v)
    return out


def _fresh(v: Vendor, after: datetime) -> bool:
    return v.fetched_at is not None and v.fetched_at >= after


def rank(vendors: list[Vendor]) -> list[Vendor]:
    """Saved suppliers first, then vendors with a phone in search order, phoneless last."""
    return sorted(
        vendors,
        key=lambda v: (
            not v.is_supplier,
            not v.phone,
            (v.meta or {}).get("rank", 999),
            v.id or 0,
        ),
    )


def with_phone(vendors: list[Vendor]) -> list[Vendor]:
    return [v for v in vendors if v.phone]


def find_vendors(
    db: Session, shop: Shop, product: Product, *, progress: Progress | None = None
) -> Result:
    """Up to TARGET vendors, best first. Commits; Crustdata runs only without a fresh search."""
    group = category_group(product.category)
    pool = applicable(db, shop, product.category)
    if len(with_phone(pool)) >= TARGET or _searched_recently(db, shop, group):
        return Result(rank(pool)[:TARGET], source="cache")
    db.commit()  # never wait for the group lock while holding the SQLite write lock
    with _group_lock(shop.id, group[0]):
        db.expire_all()
        pool = applicable(db, shop, product.category)
        have = len(with_phone(pool))
        if have >= TARGET or _searched_recently(db, shop, group):
            return Result(rank(pool)[:TARGET], source="cache")
        db.commit()
        counted = {v.crustdata_company_id for v in with_phone(pool)}
        result = discover(
            db, shop, product, group, need=TARGET - have, counted=counted, progress=progress
        )
    db.expire_all()
    result.vendors = rank(applicable(db, shop, product.category))[:TARGET]
    return result


_LOCKS: dict[tuple[int, str], threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _group_lock(shop_id: int, group_key: str) -> threading.Lock:
    """One search per shop × industry group at a time (single uvicorn worker, §1)."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault((shop_id, group_key), threading.Lock())


def _cache_key(shop: Shop, group: list[str]) -> str:
    return f"vendors.searched:{shop.id}:{group[0]}"


def _searched_recently(db: Session, shop: Shop, group: list[str]) -> bool:
    row = db.get(KV, _cache_key(shop, group))
    if row is None or not isinstance(row.value, dict):
        return False
    try:
        at = datetime.fromisoformat(row.value["at"])
    except (KeyError, TypeError, ValueError):
        return False
    return at >= utcnow() - timedelta(days=CACHE_DAYS)


def _mark_searched(db: Session, shop: Shop, group: list[str], radius: int, found: int) -> None:
    value = {"at": utcnow().isoformat(), "radius_km": radius, "found": found}
    row = db.get(KV, _cache_key(shop, group))
    if row is None:
        db.add(KV(key=_cache_key(shop, group), value=value))
    else:
        row.value = value


def _center(shop: Shop) -> dict | None:
    if shop.lat is not None and shop.lng is not None:
        return {"lat_lng": [shop.lat, shop.lng]}
    if shop.city:
        return {"location": f"{shop.city}, India"}
    return None


def company_body(keywords: list[str], center: dict, radius_km: int) -> dict:
    phrases = [k for k in keywords if "distributor" in k.lower()]
    industries = [k for k in keywords if k not in phrases]
    extra = [GENERIC_INDUSTRIES[k] for k in industries if k in GENERIC_INDUSTRIES]
    industries = list(dict.fromkeys(industries + extra + [GENERIC_INDUSTRIES["*"]]))
    query = (
        " ".join(phrases) if phrases else f"{industries[0]} distributor"
    ) + " wholesaler stockist"
    return {
        "search": {"query": query, "mode": "hybrid"},
        "filters": {
            "op": "and",
            "conditions": [
                {
                    "field": "locations.headquarters",
                    "type": "geo_distance",
                    "value": {**center, "distance": radius_km, "unit": "km"},
                },
                {"field": "basic_info.status", "type": "=", "value": "active"},
                {
                    "field": "basic_info.industries",
                    "type": "in",
                    "value": industries,
                },
                {"field": "basic_info.employee_count_range", "type": "in", "value": SMALL_TEAMS},
            ],
        },
        "fields": COMPANY_FIELDS,
        "limit": COMPANY_LIMIT,
    }


def person_body(company_ids: list[int]) -> dict:
    """Everyone currently at the companies (small teams); titles are ranked afterwards."""
    return {
        "filters": {
            "field": "experience.employment_details.current.company_id",
            "type": "in",
            "value": company_ids,
        },
        "fields": PERSON_FIELDS,
        "limit": PEOPLE_LIMIT,
    }


def contact_body(person_id: int) -> dict:
    return {"crustdata_person_ids": [person_id], "fields": ["contact.phone_numbers"]}


class Run:
    """One search's state, shared with the contact-lookup threads."""

    def __init__(self, fixture: dict | None):
        self.fixture = fixture
        self.credits = 0.0
        self.failed = False
        self._lock = threading.Lock()

    def call(self, path: str, body: dict, shop_id: int):
        """Fixture, or a real call in its own short session (holds the write lock only to log)."""
        if self.fixture is not None:
            return from_fixture(self.fixture, path, body)
        logged: list[Event] = []

        def keep(sess: Session, _ctx) -> None:
            logged.extend(o for o in sess.new if isinstance(o, Event))

        with database.session() as s:
            sa_event.listen(s, "after_flush", keep)
            data = crustdata.post(path, body, db=s, shop_id=shop_id)
            s.commit()
        spent = sum(float(e.payload.get("credits") or 0) for e in logged)
        with self._lock:
            self.credits += spent
            self.failed = self.failed or data is None
        return data


def discover(
    db: Session,
    shop: Shop,
    product: Product,
    group: list[str],
    *,
    need: int,
    counted: set[str | None] = frozenset(),
    progress: Progress | None = None,
) -> Result:
    """30 km first; widens to 75 km while fewer than `need` vendors with a phone were found."""
    center = _center(shop)
    if center is None:
        return Result([], source="none", error="no_location")
    if not settings.CRUSTDATA_API_KEY and not settings.DEMO_MODE:
        return Result([], source="none", error="no_key")
    run = Run(None if settings.CRUSTDATA_API_KEY else load_fixture())
    keywords = (categories.CATEGORIES.get(product.category) or categories.CATEGORIES["other"])[
        "industry_keywords"
    ]
    known = {
        v.crustdata_company_id: v
        for v in db.scalars(select(Vendor).where(Vendor.shop_id == shop.id))
        if v.crustdata_company_id
    }
    db.commit()  # every statement on a job session takes the write lock; release it before HTTP
    fresh_after = utcnow() - timedelta(days=CACHE_DAYS)
    got: set[str] = set()
    seen: set[str] = set()
    stats = {"companies": 0, "contact_calls": 0}
    searched = None
    for radius in RADII_KM:
        body = company_body(keywords, center, radius)
        data = run.call(COMPANY_SEARCH, body, shop.id)
        if data is None and run.fixture is None and settings.DEMO_MODE:
            run = Run(load_fixture())
            data = run.call(COMPANY_SEARCH, body, shop.id)
        if data is None:
            break
        searched = radius
        companies = [c for c in parse_companies(data) if c["id"] not in seen]
        for company in companies:
            company["rank"] = len(seen)
            seen.add(company["id"])
        stats["companies"] = len(seen)
        if progress and companies:
            progress("companies", {"count": len(seen), "radius_km": radius})

        lookup = []
        for company in companies:
            existing = known.get(company["id"])
            if existing is not None and _fresh(existing, fresh_after):
                existing.categories = sorted(set(existing.categories or []) | set(group))
                if existing.phone and company["id"] not in counted:
                    got.add(company["id"])
            elif company["wa_phone"]:
                _save(db, shop, product, company, group, radius, run, company["wa_phone"])
                got.add(company["id"])
            else:
                lookup.append(company)
        db.commit()

        budget = MAX_CONTACT_CALLS - stats["contact_calls"]
        tried: set[str] = set()
        if lookup and len(got) < need and budget > 0:
            ids = [int(c["id"]) for c in lookup]
            people = run.call(PERSON_SEARCH, person_body(ids), shop.id)
            if people is not None:
                by_company = parse_people(people)
                tried = {c["id"] for c in lookup if c["id"] not in by_company}
                queue = contact_queue(lookup, by_company)
                stats["contact_calls"] += _enrich(
                    db, shop, product, queue, group, radius, run, got, need, budget, tried
                )
        # Cached as phoneless only when really looked up; skipped or failed ones stay unknown.
        for company in lookup:
            if company["id"] in tried and company["id"] not in got:
                _save(db, shop, product, company, group, radius, run, None)
        db.commit()
        if len(got) >= need:
            break
    stats["credits"] = round(run.credits, 2)
    if searched is None:
        return Result([], source="none", error="failed", stats=stats)
    # Only a complete, paid search is remembered: failures retry, fixture runs cost nothing.
    if run.fixture is None and not run.failed:
        _mark_searched(db, shop, group, searched, len(got))
    db.commit()
    source = "demo" if run.fixture is not None else "crustdata"
    return Result([], source=source, radius_km=searched, stats=stats)


def _enrich(db, shop, product, queue, group, radius, run, got, need, budget, tried) -> int:
    """Contact lookups, POOL at a time; each vendor is saved and announced as its phone arrives."""
    calls = 0
    items = iter(queue)
    with ThreadPoolExecutor(POOL, thread_name_prefix="vendors") as ex:
        pending: dict = {}

        def submit_next() -> None:
            nonlocal calls
            for company, person in items:
                busy = {c["id"] for c, _ in pending.values()}
                if company["id"] in got or company["id"] in busy:
                    continue
                calls += 1
                body = contact_body(person["id"])
                pending[ex.submit(run.call, CONTACT_ENRICH, body, shop.id)] = (company, person)
                return

        for _ in range(min(need - len(got), POOL, budget)):
            submit_next()
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for fut in done:
                company, person = pending.pop(fut)
                data = fut.result()
                if data is not None:
                    tried.add(company["id"])
                phone = parse_phone(data)
                if phone and company["id"] not in got:
                    got.add(company["id"])
                    _save(db, shop, product, company, group, radius, run, phone, person)
                    db.commit()
                if len(got) + len(pending) < need and calls < budget:
                    submit_next()
    return calls


def _save(db, shop, product, company, group, radius, run, phone, person=None) -> Vendor:
    def existing() -> Vendor | None:
        return db.scalar(
            select(Vendor).where(
                Vendor.shop_id == shop.id, Vendor.crustdata_company_id == company["id"]
            )
        )

    vendor = existing()
    if vendor is None:
        vendor = Vendor(shop_id=shop.id, crustdata_company_id=company["id"], name=company["name"])
        try:
            with db.begin_nested():
                db.add(vendor)
        except IntegrityError:  # another search saved it first
            vendor = existing()
    vendor.name = company["name"]
    vendor.city = company["city"]
    vendor.address = company["address"]
    vendor.website = company["website"]
    vendor.phone = phone or vendor.phone
    if person:
        vendor.contact_name, vendor.contact_title = person["name"], person["title"]
    vendor.categories = sorted(set(vendor.categories or []) | set(group))
    vendor.source = "demo" if run.fixture is not None else "crustdata"
    vendor.fetched_at = utcnow()
    vendor.meta = {
        **(vendor.meta or {}),
        "rank": company["rank"],
        "within_km": radius,
        "employees": company["employees"],
        "profile_url": company["profile_url"],
    }
    db.flush()
    if vendor.phone:
        emit(
            db,
            shop.id,
            "vendor.search",
            {
                "product_id": product.id,
                "status": "found",
                "vendor_id": vendor.id,
                "name": vendor.name,
            },
        )
    return vendor


def load_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def from_fixture(fixture: dict, path: str, body: dict):
    data = fixture.get(path)
    if path == CONTACT_ENRICH and isinstance(data, list):
        wanted = set(body.get("crustdata_person_ids") or [])
        return [row for row in data if _person_id(row) in wanted]
    return data


def _person_id(row: dict) -> int | None:
    for match in row.get("matches") or []:
        return (match.get("person_data") or {}).get("crustdata_person_id")
    return None


def parse_companies(data) -> list[dict]:
    out, seen = [], set()
    rows = data.get("companies") if isinstance(data, dict) else None
    for row in rows or []:
        cid = row.get("crustdata_company_id")
        info = row.get("basic_info") or {}
        loc = row.get("locations") or {}
        name = (info.get("name") or "").strip()
        if not cid or not name or str(cid) in seen:
            continue
        seen.add(str(cid))
        website = info.get("website") or info.get("primary_domain") or None
        match = _WA_ME.search(website or "")
        out.append(
            {
                "id": str(cid),
                "name": name[:200],
                "city": loc.get("city") or None,
                "address": loc.get("street_address") or loc.get("headquarters") or None,
                "website": None if match else website,
                "wa_phone": normalize_phone(match.group(1)) if match else None,
                "employees": info.get("employee_count_range") or None,
                "profile_url": info.get("professional_network_url") or None,
            }
        )
    return out


def parse_people(data) -> dict[str, list[dict]]:
    """company id → people at it, best title first."""
    by_company: dict[str, list[dict]] = {}
    rows = data.get("profiles") if isinstance(data, dict) else None
    for row in rows or []:
        pid = row.get("crustdata_person_id")
        profile = row.get("basic_profile") or {}
        current = ((row.get("experience") or {}).get("employment_details") or {}).get("current")
        if not pid or not isinstance(current, list):
            continue
        for role in current:
            cid = role.get("crustdata_company_id") or role.get("company_id")
            if not cid:
                continue
            title = role.get("title") or profile.get("current_title") or ""
            person = {
                "id": int(pid),
                "name": (profile.get("name") or "").strip()[:120] or None,
                "title": title.strip()[:120] or None,
                "score": title_score(title),
            }
            people = by_company.setdefault(str(cid), [])
            if all(p["id"] != person["id"] for p in people):
                people.append(person)
    for people in by_company.values():
        people.sort(key=lambda p: -p["score"])
    return by_company


def title_score(title: str) -> int:
    title = (title or "").lower()
    return next((score for pattern, score in _TITLE_SCORES if pattern.search(title)), 0)


def contact_queue(companies: list[dict], people: dict[str, list[dict]]) -> list[tuple]:
    """Best person of each company in rank order, then each company's second person."""
    queue = []
    for depth in range(2):
        for company in companies:
            persons = people.get(company["id"]) or []
            if len(persons) > depth:
                queue.append((company, persons[depth]))
    return queue


def parse_phone(data) -> str | None:
    """First Indian mobile (else any number) from a contact-enrich response, as +<digits>."""
    numbers: list[tuple[int, str]] = []
    for row in data if isinstance(data, list) else []:
        for match in row.get("matches") or []:
            contact = (match.get("person_data") or {}).get("contact") or {}
            for info in contact.get("phone_numbers_info") or []:
                code = re.sub(r"\D", "", info.get("country_code") or "")
                phone = normalize_phone(code + (info.get("phone_number") or ""))
                if phone:
                    preferred = info.get("type") == "mobile" and phone.startswith("+91")
                    numbers.append((0 if preferred else 1, phone))
            for raw in contact.get("phone_numbers") or []:
                phone = normalize_phone(raw if isinstance(raw, str) else "")
                if phone:
                    numbers.append((1 if phone.startswith("+91") else 2, phone))
    return min(numbers)[1] if numbers else None


def normalize_phone(raw: str) -> str | None:
    """+<country><number>; bare 10-digit Indian mobiles get +91. None when implausible."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        digits = "91" + digits
    if not 11 <= len(digits) <= 15:
        return None
    return "+" + digits


def mask(phone: str | None) -> str:
    return "…" + re.sub(r"\D", "", phone)[-4:] if phone else ""
