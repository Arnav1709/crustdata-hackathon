import hashlib
import json
import logging
import time

import httpx
import pytest

from app import crustdata, llm
from app.config import settings
from app.models import Event

GROQ_CHAT = "https://api.groq.com/openai/v1/chat/completions"
GROQ_STT = "https://api.groq.com/openai/v1/audio/transcriptions"
CRUST = "https://api.crustdata.com/company/search"


def groq_reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def gemini_reply(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "steps": [
                {"type": "thought"},
                {"type": "model_output", "content": [{"type": "text", "text": text}]},
            ]
        },
    )


@pytest.fixture
def keys(monkeypatch):
    for name in ("GROQ_API_KEY", "GEMINI_API_KEY", "CRUSTDATA_API_KEY"):
        monkeypatch.setattr(settings, name, f"secret-{name}")


@pytest.fixture(autouse=True)
def fresh_quota():
    llm._exhausted.clear()
    yield
    llm._exhausted.clear()


def rate_limited(**headers) -> httpx.Response:
    return httpx.Response(429, json={"error": {"code": "rate_limit_exceeded"}}, headers=headers)


def sent_model(call) -> str:
    return json.loads(call.request.content)["model"]


def test_no_keys_means_none_and_no_calls(respx_mock):
    assert llm.chat_json("s", "u") is None
    assert llm.vision_json("p", b"img", "image/png") is None
    assert llm.transcribe(b"ogg", "a.ogg") is None
    assert crustdata.post("/company/search", {}) is None
    assert respx_mock.calls.call_count == 0


def test_chat_json_groq(keys, respx_mock):
    route = respx_mock.post(GROQ_CHAT).mock(return_value=groq_reply('{"items": [1]}'))
    assert llm.chat_json("sys", "user") == {"items": [1]}
    body = json.loads(route.calls[0].request.content)
    assert body["temperature"] == 0 and body["response_format"] == {"type": "json_object"}
    assert route.calls[0].request.headers["authorization"] == "Bearer secret-GROQ_API_KEY"


def test_chat_json_falls_back_to_gemini_on_timeout(keys, respx_mock):
    respx_mock.post(GROQ_CHAT).mock(side_effect=httpx.ReadTimeout("slow"))
    gemini = respx_mock.post(llm.GEMINI_URL).mock(
        return_value=gemini_reply('```json\n{"a": 1}\n```')
    )
    assert llm.chat_json("sys", "user") == {"a": 1}
    assert gemini.calls[0].request.headers["x-goog-api-key"] == "secret-GEMINI_API_KEY"
    assert "key=" not in str(gemini.calls[0].request.url)


def test_chat_json_timeout_everywhere_is_none(keys, respx_mock, caplog):
    respx_mock.post(GROQ_CHAT).mock(side_effect=httpx.ConnectTimeout("x"))
    respx_mock.post(llm.GEMINI_URL).mock(return_value=httpx.Response(503))
    with caplog.at_level(logging.INFO):
        assert llm.chat_json("s", "u") is None
    assert "secret" not in caplog.text


def test_parse_json_tolerates_think_and_fences():
    assert llm.parse_json('<think>hmm</think>{"x": 2}') == {"x": 2}
    assert llm.parse_json('Sure! {"x": 3} done') == {"x": 3}
    assert llm.parse_json("not json") is None


def test_vision_json_sends_inline_image(keys, respx_mock):
    route = respx_mock.post(llm.GEMINI_URL).mock(return_value=gemini_reply('{"rows": []}'))
    assert llm.vision_json("read", b"\x89PNG", "image/png") == {"rows": []}
    parts = json.loads(route.calls[0].request.content)["input"]
    assert parts[1] == {"type": "image", "data": "iVBORw==", "mime_type": "image/png"}


def test_transcribe_groq_hindi(keys, respx_mock):
    route = respx_mock.post(GROQ_STT).mock(
        return_value=httpx.Response(200, json={"text": " पीसीएम बारह "})
    )
    assert llm.transcribe(b"ogg", "a.ogg") == "पीसीएम बारह"
    sent = route.calls[0].request.content
    assert b'name="language"\r\n\r\nhi' in sent and b'name="prompt"' not in sent
    assert b'name="model"\r\n\r\nwhisper-large-v3-turbo' in sent
    llm.transcribe(b"ogg", "a.ogg", model="whisper-large-v3")
    assert b'name="model"\r\n\r\nwhisper-large-v3\r\n' in route.calls.last.request.content


def test_transcribe_recorded_fallback_in_demo_mode(monkeypatch, respx_mock):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    audio = b"fake ogg bytes"
    demo = settings.DATA_DIR / "demo"
    demo.mkdir(parents=True)
    (demo / "recorded.json").write_text(
        json.dumps({hashlib.sha256(audio).hexdigest(): {"transcript": "ORS 8 bika"}})
    )
    assert llm.transcribe(audio, "a.ogg") == "ORS 8 bika"
    assert llm.transcribe(b"other", "b.ogg") is None
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    assert llm.transcribe(audio, "a.ogg") is None


def test_crustdata_success_logs_call_with_credits(keys, respx_mock, db, shop):
    route = respx_mock.post(CRUST).mock(
        return_value=httpx.Response(200, json={"companies": []}, headers={"x-credits-used": "3"})
    )
    assert crustdata.post("/company/search", {"q": 1}, db=db, shop_id=shop.id) == {"companies": []}
    headers = route.calls[0].request.headers
    assert headers["x-api-version"] == "2025-11-01"
    assert headers["authorization"] == "Bearer secret-CRUSTDATA_API_KEY"
    db.commit()
    event = db.query(Event).filter_by(type="crustdata.call").one()
    assert event.payload["path"] == "/company/search"
    assert (event.payload["status"], event.payload["credits"]) == (200, 3.0)


def test_crustdata_retries_once_on_5xx(keys, respx_mock):
    route = respx_mock.post(CRUST).mock(
        side_effect=[httpx.Response(502), httpx.Response(200, json={"ok": True})]
    )
    assert crustdata.post("/company/search", {}) == {"ok": True}
    assert route.call_count == 2


def test_crustdata_retry_does_not_hold_the_write_lock(keys, respx_mock, db, shop):
    from app import db as database

    def second(request):
        other = database.get_engine().raw_connection()
        try:  # raises "database is locked" if the first attempt's log still holds the lock
            other.execute("PRAGMA busy_timeout = 100")
            other.execute("BEGIN IMMEDIATE")
            other.execute("ROLLBACK")
        finally:
            other.close()
        return httpx.Response(200, json={"ok": True})

    db.commit()
    respx_mock.post(CRUST).mock(side_effect=[httpx.Response(503), second])
    assert crustdata.post("/company/search", {}, db=db, shop_id=shop.id) == {"ok": True}
    db.commit()
    statuses = [e.payload["status"] for e in db.query(Event).filter_by(type="crustdata.call")]
    assert statuses == [503, 200]


def test_crustdata_log_failure_never_raises(keys, respx_mock, db, shop, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db gone")

    monkeypatch.setattr(crustdata, "emit", boom)
    respx_mock.post(CRUST).mock(return_value=httpx.Response(200, json={"ok": True}))
    assert crustdata.post("/company/search", {}, db=db, shop_id=shop.id) == {"ok": True}


def test_crustdata_timeout_twice_is_none(keys, respx_mock):
    route = respx_mock.post(CRUST).mock(side_effect=httpx.ReadTimeout("slow"))
    assert crustdata.post("/company/search", {}) is None
    assert route.call_count == 2


def test_crustdata_402_not_retried(keys, respx_mock, caplog):
    route = respx_mock.post(CRUST).mock(return_value=httpx.Response(402, json={"error": "credits"}))
    with caplog.at_level(logging.INFO):
        assert crustdata.post("/company/search", {}) is None
    assert route.call_count == 1
    assert "secret" not in caplog.text


def test_httpx_request_urls_not_logged():
    from app.main import configure_logging

    configure_logging()
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


def test_gemini_fallback_gets_its_own_longer_timeout(keys, respx_mock):
    respx_mock.post(GROQ_CHAT).mock(return_value=httpx.Response(500))
    gemini = respx_mock.post(llm.GEMINI_URL).mock(return_value=gemini_reply('{"a": 1}'))
    assert llm.chat_json("s", "u", timeout=2.5) == {"a": 1}
    assert gemini.calls[0].request.extensions["timeout"]["read"] == llm.GEMINI_FALLBACK_TIMEOUT


def test_chat_json_rotates_past_rate_limited_models_and_remembers(keys, respx_mock, caplog):
    route = respx_mock.post(GROQ_CHAT).mock(
        side_effect=[
            rate_limited(**{"retry-after": "900"}),
            groq_reply('{"n": 1}'),
            groq_reply('{"n": 2}'),
        ]
    )
    with caplog.at_level(logging.WARNING):
        assert llm.chat_json("s", "u") == {"n": 1}
        assert llm.chat_json("s", "u") == {"n": 2}
    models = [sent_model(c) for c in route.calls]
    assert models == ["qwen/qwen3.8-27b", "openai/gpt-oss-120b", "openai/gpt-oss-120b"]
    assert json.loads(route.calls[1].request.content)["reasoning_effort"] == "low"
    assert caplog.text.count("rate-limited") == 1


def test_chat_json_all_groq_models_limited_falls_back_to_gemini(keys, respx_mock):
    groq = respx_mock.post(GROQ_CHAT).mock(return_value=rate_limited())
    respx_mock.post(llm.GEMINI_URL).mock(return_value=gemini_reply('{"a": 1}'))
    assert llm.chat_json("s", "u") == {"a": 1}
    assert groq.call_count == 3
    assert llm.chat_json("s", "u") == {"a": 1}
    assert groq.call_count == 3  # every model skipped without a request


def test_rate_limit_uses_daily_reset_when_requests_run_out(keys, respx_mock):
    respx_mock.post(GROQ_CHAT).mock(
        side_effect=[
            rate_limited(
                **{
                    "retry-after": "2",
                    "x-ratelimit-remaining-requests": "0",
                    "x-ratelimit-reset-requests": "14m24.5s",
                }
            ),
            groq_reply("{}"),
        ]
    )
    before = time.monotonic()
    llm.chat_json("s", "u")
    assert llm._exhausted["qwen/qwen3.8-27b"] - before == pytest.approx(864.5, abs=1)


def test_rate_limited_model_is_retried_after_reset(keys, respx_mock):
    route = respx_mock.post(GROQ_CHAT).mock(return_value=groq_reply('{"ok": true}'))
    llm._exhausted["qwen/qwen3.8-27b"] = time.monotonic() - 1
    assert llm.chat_json("s", "u") == {"ok": True}
    assert sent_model(route.calls[0]) == "qwen/qwen3.8-27b"


def test_transcribe_rotates_to_large_v3_on_429(keys, respx_mock):
    route = respx_mock.post(GROQ_STT).mock(
        side_effect=[rate_limited(), httpx.Response(200, json={"text": "ORS 8"})]
    )
    assert llm.transcribe(b"ogg", "a.ogg") == "ORS 8"
    assert b"whisper-large-v3\r\n" in route.calls[1].request.content
    assert llm._exhausted.keys() == {"whisper-large-v3-turbo"}
    # an explicit model that is rate-limited is skipped without a request
    llm._exhausted["whisper-large-v3"] = time.monotonic() + 60
    assert llm.transcribe(b"ogg", "a.ogg", model="whisper-large-v3") is None
    assert route.call_count == 2


def test_groq_rotation_keeps_one_overall_timeout(keys, respx_mock, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")

    def slow_429(request):
        now[0] += 1.9
        return rate_limited()

    route = respx_mock.post(GROQ_CHAT).mock(side_effect=slow_429)
    assert llm.chat_json("s", "u", timeout=2.0) is None
    assert route.call_count == 1  # 0.1 s left after the 429: too little for the next model
