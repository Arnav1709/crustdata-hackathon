import logging
import re
import threading
import time
from datetime import timedelta

from sqlalchemy import select

from app.config import settings
from app.db import utcnow
from app.features.vendors import search
from app.models import Job, QuoteRequest, Vendor


def out_texts(events_of) -> list[str]:
    return [m["text"] for m in events_of("chat.message") if m["direction"] == "out"]


def last_out(events_of) -> dict:
    return [m for m in events_of("chat.message") if m["direction"] == "out"][-1]


def test_cold_search_finds_five_vendors_with_phones(
    chat, inbound, run_jobs, events_of, db, shop, paracetamol, crust
):
    first = chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    assert "डिस्ट्रीब्यूटर" in first[1]["payload"]["text"]
    assert db.scalar(select(Job.job_type)) == "vendors.search"
    run_jobs()

    vendors = db.scalars(select(Vendor).where(Vendor.phone.is_not(None))).all()
    assert len(vendors) >= 5
    result = last_out(events_of)
    links = [b["url"] for row in result["buttons"] for b in row if "url" in b]
    assert len(links) == 5
    for link in links:
        assert re.fullmatch(r"https://wa\.me/\d{11,15}\?text=[^ ]+", link)
    assert result["buttons"][-1][0]["action"] == f"quotes.reply:{paracetamol.id}"
    quotes = db.scalars(select(QuoteRequest)).all()
    assert {(q.status, q.channel, q.quantity) for q in quotes} == {("sent", "link", 200)}
    assert len(quotes) == 5

    statuses = [e["status"] for e in events_of("vendor.search")]
    assert statuses[0] == "started" and statuses[-1] == "done" and "found" in statuses
    done = events_of("vendor.search")[-1]
    assert done["count"] == 5 and done["source"] == "crustdata" and done["credits"] > 0
    calls = events_of("crustdata.call")
    assert calls and all("credits" in c and c["status"] == 200 for c in calls)
    assert done["credits"] == round(sum(c["credits"] for c in calls), 2)
    assert any("किमी" in t for t in out_texts(events_of))  # progress message streamed


def test_request_bodies_match_crustdata_contract(chat, inbound, run_jobs, paracetamol, crust):
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    company = crust.bodies[search.COMPANY_SEARCH][0]
    geo, status, industries, teams = company["filters"]["conditions"]
    assert geo == {
        "field": "locations.headquarters",
        "type": "geo_distance",
        "value": {"lat_lng": [21.1458, 79.0882], "distance": 30, "unit": "km"},
    }
    assert status == {"field": "basic_info.status", "type": "=", "value": "active"}
    assert "Wholesale Drugs and Sundries" in industries["value"]
    assert company["search"]["mode"] == "hybrid"
    person = crust.bodies[search.PERSON_SEARCH][0]
    assert person["filters"]["field"] == "experience.employment_details.current.company_id"
    for body in crust.bodies[search.CONTACT_ENRICH]:
        assert (
            body["fields"] == ["contact.phone_numbers"] and len(body["crustdata_person_ids"]) == 1
        )


def test_radius_widens_when_too_few_phones(chat, inbound, run_jobs, db, paracetamol, crust):
    crust.near = 2
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    radii = [
        b["filters"]["conditions"][0]["value"]["distance"]
        for b in crust.bodies[search.COMPANY_SEARCH]
    ]
    assert radii == [30, 75]
    phones = db.scalars(select(Vendor).where(Vendor.phone.is_not(None))).all()
    assert len(phones) >= 5
    assert {(v.meta or {}).get("within_km") for v in phones} == {30, 75}
    # the second person search only asks about companies first seen at 75 km
    first, second = crust.bodies[search.PERSON_SEARCH]
    assert not set(first["filters"]["value"]) & set(second["filters"]["value"])


def test_second_search_within_30_days_is_free_and_fast(
    chat, inbound, run_jobs, events_of, db, paracetamol, make_product, crust
):
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    calls = crust.calls()
    # same industry group (pharma) for another product: served from the cache too
    ors = make_product(name="ORS sachets", category="ors_hydration", unit="sachet")
    started = time.perf_counter()
    chat(inbound("callback", action=f"vendors.find:{ors.id}"))
    run_jobs()
    assert time.perf_counter() - started < 1.0
    assert crust.calls() == calls
    done = events_of("vendor.search")[-1]
    assert (done["source"], done["count"], done["credits"]) == ("cache", 5, 0)
    assert db.scalar(select(QuoteRequest).where(QuoteRequest.product_id == ors.id)) is not None


def test_stale_cache_searches_again(chat, inbound, run_jobs, db, paracetamol, crust):
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    calls = crust.calls(search.COMPANY_SEARCH)
    old = utcnow() - timedelta(days=31)
    for v in db.scalars(select(Vendor)):
        v.fetched_at = old
    from app.models import KV

    for row in db.scalars(select(KV)):
        row.value = {**row.value, "at": old.isoformat()}
    db.commit()
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    assert crust.calls(search.COMPANY_SEARCH) > calls


def test_saved_suppliers_come_first(
    chat, inbound, run_jobs, events_of, db, shop, paracetamol, crust
):
    db.add(
        Vendor(
            shop_id=shop.id,
            name="Old Faithful Agencies",
            phone="+919000000199",
            is_supplier=True,
            source="saved",
            categories=["fever_pain"],
        )
    )
    db.commit()
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    text = last_out(events_of)["text"]
    assert text.index("Old Faithful Agencies") < text.index("2.")
    assert len(crust.bodies[search.CONTACT_ENRICH]) <= search.MAX_CONTACT_CALLS


def test_skipped_lookups_are_not_cached_as_phoneless(
    chat, inbound, run_jobs, db, shop, paracetamol, make_product, crust
):
    db.add(
        Vendor(
            shop_id=shop.id,
            name="Old Faithful Agencies",
            phone="+919000000199",
            is_supplier=True,
            source="saved",
            categories=["fever_pain"],
        )
    )
    db.commit()
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    odomos = make_product(name="Odomos cream", category="mosquito_repellent", unit="tube")
    chat(inbound("callback", action=f"vendors.find:{odomos.id}"))
    run_jobs()
    asked = db.scalars(select(QuoteRequest).where(QuoteRequest.product_id == odomos.id)).all()
    assert len(asked) == 5


def test_search_speed_with_mocked_latency(chat, inbound, run_jobs, paracetamol, crust):
    crust.latency = 0.3
    started = time.perf_counter()
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    assert time.perf_counter() - started < 3.0


def test_demo_mode_without_key_uses_fixture(
    chat, inbound, run_jobs, events_of, db, paracetamol, no_network, monkeypatch
):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    assert no_network.calls.call_count == 0
    assert events_of("vendor.search")[-1]["source"] == "demo"
    assert (
        len(
            db.scalars(
                select(Vendor).where(Vendor.source == "demo", Vendor.phone.is_not(None))
            ).all()
        )
        >= 5
    )


def test_no_key_no_demo_explains(
    chat, inbound, run_jobs, events_of, shop, db, paracetamol, no_network
):
    shop.language = "en"
    db.commit()
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    assert "not set up" in last_out(events_of)["text"]
    assert no_network.calls.call_count == 0


def test_double_tap_find_queues_one_search(chat, inbound, db, paracetamol, crust):
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    again = chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    assert "जारी" in again[1]["payload"]["text"]
    assert len(db.scalars(select(Job)).all()) == 1


def test_foreign_product_is_not_found(chat, inbound, db, shop, make_product, crust):
    from app.models import Shop

    other = Shop(name="Other", phone="+919800000002")
    db.add(other)
    db.commit()
    foreign = make_product(name="Other PCM", shop_id=other.id)
    reply = chat(inbound("callback", action=f"vendors.find:{foreign.id}"))
    assert reply[1]["payload"]["text"] == "यह आइटम उपलब्ध नहीं है।"


def test_phone_numbers_never_logged(chat, inbound, run_jobs, db, paracetamol, crust, caplog):
    with caplog.at_level(logging.DEBUG):
        chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
        run_jobs()
    digits = [re.sub(r"\D", "", v.phone) for v in db.scalars(select(Vendor)) if v.phone]
    assert digits
    for d in digits:
        assert d[-10:] not in caplog.text


def test_phone_parsing():
    assert search.normalize_phone("090000 00199") == "+919000000199"
    assert search.normalize_phone("+1 415-555-0100") == "+14155550100"
    assert search.normalize_phone("12345") is None
    row = {
        "matches": [
            {
                "person_data": {
                    "contact": {
                        "phone_numbers": ["+1 415-555-0100", "+91 90000 00198"],
                        "phone_numbers_info": [
                            {"country_code": "+1", "phone_number": "4155550100", "type": "work"},
                            {"country_code": "+91", "phone_number": "9000000198", "type": "mobile"},
                        ],
                    }
                }
            }
        ]
    }
    assert search.parse_phone([row]) == "+919000000198"
    assert search.parse_phone([]) is None
    assert (
        search.parse_companies(
            {
                "companies": [
                    {
                        "crustdata_company_id": 1,
                        "basic_info": {"name": "X", "website": "https://wa.me/919000000197"},
                    }
                ]
            }
        )[0]["wa_phone"]
        == "+919000000197"
    )
    assert (
        search.title_score("Managing Partner")
        > search.title_score("Sales Executive")
        > search.title_score("QA")
    )


def test_concurrent_searches_in_one_group_spend_once(db, shop, paracetamol, make_product, crust):
    from app import db as database
    from app.models import Product, Shop

    ors = make_product(name="ORS sachets", category="ors_hydration", unit="sachet")
    crust.latency = 0.2
    errors = []

    def run(product_id):
        try:
            with database.write_session() as s:
                search.find_vendors(s, s.get(Shop, shop.id), s.get(Product, product_id))
                s.commit()
        except Exception as exc:  # surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(pid,)) for pid in (paracetamol.id, ors.id)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert not errors
    assert crust.calls(search.COMPANY_SEARCH) == 1
    db.expire_all()
    ids = [v.crustdata_company_id for v in db.scalars(select(Vendor))]
    assert len(ids) == len(set(ids))


def test_failed_lookups_are_retried_not_cached(chat, inbound, run_jobs, db, paracetamol, crust):
    from app.models import KV

    crust.fail[search.CONTACT_ENRICH] = 99
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    assert db.scalar(select(KV)) is None  # no 30-day marker after a failed call
    failed_people = {b["crustdata_person_ids"][0] for b in crust.bodies[search.CONTACT_ENRICH]}
    with_people = {
        str(role["crustdata_company_id"])
        for p in crust.data[search.PERSON_SEARCH]["profiles"]
        for role in p["experience"]["employment_details"]["current"]
    }
    phoneless = {
        v.crustdata_company_id for v in db.scalars(select(Vendor).where(Vendor.phone.is_(None)))
    }
    assert not phoneless & with_people  # failed lookups are not cached as "no phone"

    crust.fail.clear()
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    retried = {
        b["crustdata_person_ids"][0]
        for b in crust.bodies[search.CONTACT_ENRICH][len(failed_people) :]
    }
    assert failed_people & retried
    assert len(db.scalars(select(Vendor).where(Vendor.phone.is_not(None))).all()) >= 5
    assert db.scalar(select(KV)) is not None


def test_failed_person_search_sets_no_marker(chat, inbound, run_jobs, db, paracetamol, crust):
    from app.models import KV

    crust.fail[search.PERSON_SEARCH] = 2
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    assert db.scalar(select(KV)) is None


def test_demo_search_sets_no_marker_so_reset_reruns(
    chat, inbound, run_jobs, events_of, db, paracetamol, monkeypatch
):
    from app.models import KV

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    assert db.scalar(select(KV)) is None
    for row in db.scalars(select(QuoteRequest)):
        db.delete(row)
    for row in db.scalars(select(Vendor).where(Vendor.source != "crustdata")):
        db.delete(row)
    db.commit()
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    assert (events_of("vendor.search")[-1]["source"], events_of("vendor.search")[-1]["count"]) == (
        "demo",
        5,
    )
