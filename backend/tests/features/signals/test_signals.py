import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app import jobs
from app.config import settings
from app.features.signals import signals
from app.models import Job, Signal

FIXTURES = Path(__file__).parent / "fixtures"
DEMO_NEWS = Path(signals.__file__).parent / "fixtures" / "demo_news.json"
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
SEARCH = "https://api.crustdata.com/web/search/live"
DAY = date(2026, 12, 19)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def weather(rain=None, heat=None) -> dict:
    data = load(FIXTURES / "openmeteo_dry.json")
    if rain:
        data["daily"]["precipitation_sum"] = rain
    if heat:
        data["daily"]["temperature_2m_max"] = heat
    return data


RAIN = [0, 12.5, 31.0, 18.2, 2.0, 0, 0]


@pytest.fixture
def crustdata_key(monkeypatch):
    monkeypatch.setattr(settings, "CRUSTDATA_API_KEY", "test-key")


def run_signals(db, shop, day=DAY):
    jobs.enqueue(db, shop.id, "signals.daily", key=day.isoformat())
    db.commit()


def titles(db, kind=None):
    db.commit()
    q = select(Signal).order_by(Signal.id)
    return [s.title for s in db.scalars(q) if kind is None or s.kind == kind]


def test_rain_fixture_creates_weather_signal(db, shop, respx_mock, run_jobs, events_of):
    respx_mock.get(OPEN_METEO).respond(json=weather(rain=RAIN))
    run_signals(db, shop)
    run_jobs()
    rain = db.scalar(select(Signal).where(Signal.kind == "weather"))
    assert rain.title == "Heavy rain forecast"
    assert rain.multiplier == 1.2
    assert rain.categories == ["ors_hydration", "cold_cough", "mosquito_repellent", "rainwear"]
    assert (rain.starts, rain.ends) == (date(2026, 12, 20), date(2026, 12, 22))
    assert "Sun–Tue" in rain.detail
    assert signals.signal_text(rain, "hi") == "भारी बारिश का अनुमान (रवि–मंगल)"
    created = events_of("signal.created")
    assert {e["kind"] for e in created} == {"weather", "festival"}
    assert jobs.is_registered("signals.daily")
    db.commit()
    assert db.scalar(select(Job).where(Job.job_type == "forecast.refresh")).payload == {
        "product_ids": None
    }


def test_heat_rule_and_dry_week(db, shop):
    hot = weather(heat=[39, 41, 42.5, 40, 38, 36, 35])
    assert [s["title"] for s in signals.weather_rules(hot["daily"])] == ["Heatwave forecast"]
    assert signals.weather_rules(weather()["daily"]) == []


def test_festivals_within_ten_days(db, shop):
    found = signals.festival_signals(db, shop, DAY)
    assert [f["title"] for f in found] == ["Christmas"]
    assert found[0]["starts"] == date(2026, 12, 22)
    assert [f["title"] for f in signals.festival_signals(db, shop, date(2026, 12, 23))] == [
        "Christmas",
        "New Year",
    ]


def test_job_twice_on_one_date_creates_signals_once(db, shop, respx_mock, run_jobs):
    respx_mock.get(OPEN_METEO).respond(json=weather(rain=RAIN))
    run_signals(db, shop)
    run_jobs()
    jobs.enqueue(db, shop.id, "signals.daily", key="manual-1", payload={})
    db.commit()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(signals, "local_today", lambda _shop: DAY)
        run_jobs()
    assert sorted(titles(db)) == ["Christmas", "Heavy rain forecast"]
    assert db.scalar(select(func.count(Signal.id))) == 2


def test_news_classified_by_llm_and_capped(
    db, shop, respx_mock, crustdata_key, fake_llm, run_jobs, events_of
):
    respx_mock.get(OPEN_METEO).respond(json=weather())
    search = respx_mock.post(SEARCH).respond(json=load(DEMO_NEWS), headers={"x-credits-used": "1"})
    fake_llm.chat_results.append(
        {
            "signals": [
                {
                    "item": 1,
                    "title": "Dengue cases rising in Nagpur",
                    "categories": ["fever_pain", "mosquito_repellent", "made_up"],
                    "multiplier": 3.0,
                    "days": 30,
                },
                {"item": 9, "title": "Bad index", "categories": ["fever_pain"], "multiplier": 1.2},
                {"item": 0, "title": "Zero index", "categories": ["skin_care"], "multiplier": 1.2},
                {"item": -1, "title": "Negative", "categories": ["digestive"], "multiplier": 1.2},
                {
                    "item": 2,
                    "title": "Not a number",
                    "categories": ["vitamins"],
                    "multiplier": "nan",
                },
                {"item": 2, "title": "Infinite", "categories": ["diabetes"], "multiplier": 1e999},
            ]
        }
    )
    run_signals(db, shop)
    run_jobs()
    body = json.loads(search.calls[0].request.content)
    assert body["query"] == "Nagpur dengue OR flu OR outbreak"
    assert body["sources"] == ["news"] and body["location"] == "IN"
    [news] = db.scalars(select(Signal).where(Signal.kind == "news"))
    assert news.title == "Dengue cases rising in Nagpur"
    assert news.multiplier == 1.5
    assert news.categories == ["fever_pain", "mosquito_repellent"]
    assert (news.ends - news.starts).days == 14
    assert "46 new dengue cases" in news.source_text
    assert signals.signal_text(news, "hi") == "Nagpur में डेंगू के मामले बढ़ रहे हैं"
    [call] = events_of("crustdata.call")
    assert (call["path"], call["status"], call["credits"]) == ("/web/search/live", 200, 1.0)
    assert "untrusted data" in fake_llm.calls[0][1]


def test_llm_none_falls_back_to_keywords(db, shop, respx_mock, crustdata_key, fake_llm):
    respx_mock.post(SEARCH).respond(json=load(DEMO_NEWS))
    found = signals.news_signals(db, shop, DAY)
    assert [(s["title"], s["multiplier"]) for s in found] == [
        ("Dengue cases rising in Nagpur", 1.3)
    ]
    assert len(fake_llm.calls) == 1


def test_keyword_fallback_skips_declines_and_other_cities(db, shop):
    items = [
        {"title": r["title"], "snippet": r["snippet"], "url": r["url"]}
        for r in load(FIXTURES / "crustdata_news_nagpur.json")["results"]
    ]
    assert signals.classify_rules(shop, items, DAY) == []


def test_crustdata_failure_keeps_weather_and_festival(
    db, shop, respx_mock, crustdata_key, fake_llm, run_jobs
):
    respx_mock.get(OPEN_METEO).respond(json=weather(rain=RAIN))
    respx_mock.post(SEARCH).respond(status_code=500)
    run_signals(db, shop)
    run_jobs()
    assert sorted(titles(db)) == ["Christmas", "Heavy rain forecast"]
    assert fake_llm.calls == []


def test_open_meteo_failure_and_demo_news_without_key(
    db, shop, respx_mock, fake_llm, run_jobs, monkeypatch
):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    respx_mock.get(OPEN_METEO).mock(side_effect=httpx.ConnectTimeout("slow"))
    run_signals(db, shop)
    run_jobs()
    assert sorted(titles(db)) == ["Christmas", "Dengue cases rising in Nagpur"]
    news = db.scalar(select(Signal).where(Signal.kind == "news"))
    assert news.detail.startswith("[Demo] ") and news.source_text.startswith("[Demo] ")
    assert news.source_url is None


def test_rerun_with_reworded_llm_title_keeps_one_row(
    db, shop, respx_mock, crustdata_key, fake_llm, run_jobs
):
    respx_mock.get(OPEN_METEO).respond(json=weather())
    respx_mock.post(SEARCH).respond(json=load(DEMO_NEWS))
    for title in ("Dengue cases rising in Nagpur", "Nagpur dengue surge"):
        fake_llm.chat_results.append(
            {
                "signals": [
                    {"item": 1, "title": title, "categories": ["fever_pain"], "multiplier": 1.3}
                ]
            }
        )
    run_signals(db, shop)
    run_jobs()
    jobs.enqueue(db, shop.id, "signals.daily", key="manual-2")
    db.commit()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(signals, "local_today", lambda _shop: DAY)
        run_jobs()
    assert titles(db, "news") == ["Dengue cases rising in Nagpur"]


def test_keywords_match_whole_words(shop):
    item = {"title": "Nagpur: diphtheria and dengue cases climb", "snippet": "", "url": None}
    assert [s["title"] for s in signals.classify_rules(shop, [item], DAY)] == [
        "Dengue cases rising in Nagpur"
    ]
    fluid = {
        "title": "Nagpur hospitals stock IV fluids, influence of weather",
        "snippet": "",
        "url": None,
    }
    assert signals.classify_rules(shop, [fluid], DAY) == []
    flu = {"title": "Nagpur sees more flu cases", "snippet": "", "url": None}
    assert [s["title"] for s in signals.classify_rules(shop, [flu], DAY)] == [
        "Flu cases rising in Nagpur"
    ]


def test_weather_uses_shop_timezone(db, shop, respx_mock):
    shop.timezone = "Asia/Dubai"
    route = respx_mock.get(OPEN_METEO).respond(json=weather(rain=RAIN))
    found = signals.weather_signals(db, shop, DAY)
    assert route.calls[0].request.url.params["timezone"] == "Asia/Dubai"
    row = Signal(
        kind="weather",
        title=found[0]["title"],
        **{k: found[0][k] for k in ("detail", "categories", "starts", "ends")},
    )
    assert signals.detail_hi(row) == "3 दिन ≥ 10 mm बारिश (रवि–मंगल), अधिकतम 31 mm"
    row.detail = "≥ 10 mm rain on 3 days, up to 31 mm"
    assert signals.detail_hi(row).endswith("अधिकतम 31 mm")


def test_news_cached_per_city_and_day(db, shop, respx_mock, crustdata_key, fake_llm):
    search = respx_mock.post(SEARCH).respond(json=load(DEMO_NEWS))
    first = signals.news_signals(db, shop, DAY)
    db.commit()
    assert signals.news_signals(db, shop, DAY) == first
    assert (search.call_count, len(fake_llm.calls)) == (1, 1)
    signals.news_signals(db, shop, date(2026, 12, 20))
    assert search.call_count == 2


def test_news_single_short_attempt_and_failure_not_cached(
    db, shop, respx_mock, crustdata_key, fake_llm
):
    search = respx_mock.post(SEARCH).mock(side_effect=httpx.ReadTimeout("slow"))
    assert signals.news_signals(db, shop, DAY) == []
    assert search.call_count == 1
    assert search.calls[0].request.extensions["timeout"]["read"] == signals.NEWS_TIMEOUT_S
    search.mock(side_effect=None, return_value=httpx.Response(200, json=load(DEMO_NEWS)))
    assert [s["title"] for s in signals.news_signals(db, shop, DAY)] == [
        "Dengue cases rising in Nagpur"
    ]


def test_demo_news_switch_skips_crustdata(db, shop, respx_mock, fake_llm, run_jobs, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_NEWS", "fixture")
    monkeypatch.setattr(settings, "CRUSTDATA_API_KEY", "set-but-unused")
    respx_mock.get(OPEN_METEO).mock(side_effect=httpx.ConnectTimeout("slow"))
    crust = respx_mock.post(url__regex=r".*/web/search/live").mock(return_value=httpx.Response(500))
    run_signals(db, shop)
    run_jobs()
    assert not crust.called
    assert "Dengue cases rising in Nagpur" in titles(db)
