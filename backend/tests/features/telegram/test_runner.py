import asyncio
import base64
import json
import logging
import threading
import time

import httpx
import pytest

from app.agent import core, outbox
from app.agent.types import Button, Reply
from app.config import settings
from app.events import bus
from app.features.telegram import client, runner
from app.features.telegram.client import Bot
from app.models import KV

TOKEN = "123456:AAH-secret_token"
API = f"https://api.telegram.org/bot{TOKEN}"
CHAT = {"id": 42, "type": "private"}


def ok(result=True):
    return httpx.Response(200, json={"ok": True, "result": result})


def text_update(update_id, text, chat_id=42):
    chat = {"id": chat_id, "type": "private"}
    return {
        "update_id": update_id,
        "message": {"chat": chat, "from": {"id": chat_id}, "text": text},
    }


def sent(route) -> list[dict]:
    return [json.loads(call.request.content) for call in route.calls]


@pytest.fixture
async def make_runner():
    async with httpx.AsyncClient() as http:
        made = []

        def make():
            made.append(runner.Runner(Bot(TOKEN, http)))
            return made[-1]

        yield make
        for r in made:
            await r.close()


@pytest.fixture(autouse=True)
def typing(respx_mock):
    return respx_mock.post(f"{API}/sendChatAction").mock(return_value=ok())


@pytest.fixture
def handled(monkeypatch):
    """Replaces core.handle; records (inbound, perf_counter at call)."""
    calls = []

    def fake(inbound):
        calls.append((inbound, time.perf_counter()))
        return []

    monkeypatch.setattr(core, "handle", fake)
    return calls


async def settle(r: runner.Runner) -> None:
    while r._tasks:
        await asyncio.gather(*list(r._tasks), return_exceptions=True)


@pytest.mark.anyio
async def test_offset_saved_before_handling_and_not_replayed(respx_mock, make_runner, handled, db):
    seen_offsets = []
    batches = [[text_update(10, "hi"), text_update(11, "/start")]]

    def get_updates(request):
        seen_offsets.append(json.loads(request.content).get("offset"))
        if batches:
            return ok(batches.pop(0))
        raise asyncio.CancelledError  # stops the loop like a shutdown

    respx_mock.post(f"{API}/getUpdates").mock(side_effect=get_updates)
    first = make_runner()
    with pytest.raises(asyncio.CancelledError):
        await first.poll_forever()
    await settle(first)
    assert [i.text for i, _ in handled] == ["hi", "/start"]
    assert [i.kind for i, _ in handled] == ["text", "command"]
    db.expire_all()
    assert db.get(KV, runner.OFFSET_KEY).value == 12

    restarted = make_runner()  # simulated restart: resumes from the stored offset
    with pytest.raises(asyncio.CancelledError):
        await restarted.poll_forever()
    assert seen_offsets == [None, 12, 12]
    assert len(handled) == 2


@pytest.mark.anyio
async def test_update_reaches_core_fast_and_callback_answered(
    respx_mock, make_runner, handled, typing
):
    answer = respx_mock.post(f"{API}/answerCallbackQuery").mock(return_value=ok())
    r = make_runner()
    update = {
        "update_id": 5,
        "callback_query": {
            "id": "cb9",
            "data": "onb.lang:en",
            "message": {"chat": CHAT},
        },
    }
    received = time.perf_counter()
    r.dispatch([update, text_update(6, "PCM 12 bika")])
    await settle(r)
    assert sent(answer) == [{"callback_query_id": "cb9"}]
    assert sent(typing) == [{"chat_id": "42", "action": "typing"}]  # text only, not the callback
    assert handled[0][0].action == "onb.lang:en"
    delays_ms = [(at - received) * 1000 for _, at in handled]
    print(f"update received -> core.handle: {[round(d, 1) for d in delays_ms]} ms")
    assert max(delays_ms) < 100


@pytest.mark.anyio
async def test_voice_typing_download_and_store(respx_mock, make_runner, handled, typing):
    action = typing
    respx_mock.post(f"{API}/getFile").mock(return_value=ok({"file_path": "voice/file_7.oga"}))
    respx_mock.get(f"https://api.telegram.org/file/bot{TOKEN}/voice/file_7.oga").mock(
        return_value=httpx.Response(200, content=b"OggS-voice")
    )
    r = make_runner()
    voice = {"file_id": "v7", "file_size": 10, "mime_type": "audio/ogg"}
    r.dispatch([{"update_id": 1, "message": {"chat": CHAT, "voice": voice}}])
    await settle(r)
    assert sent(action) == [{"chat_id": "42", "action": "typing"}]
    inbound = handled[0][0]
    assert inbound.kind == "voice" and inbound.telegram_file_id == "v7"
    assert inbound.file.path.read_bytes() == b"OggS-voice"
    assert inbound.file.path.parent.parent == settings.DATA_DIR / "uploads"


@pytest.mark.anyio
async def test_failed_download_tells_the_shop(
    respx_mock, make_runner, handled, db, shop, events_of
):
    shop.telegram_chat_id = "42"
    db.commit()
    r = make_runner()
    big = {"file_id": "d1", "file_name": "huge.pdf", "file_size": 50 * 1024 * 1024}
    r.dispatch([{"update_id": 1, "message": {"chat": CHAT, "document": big}}])
    await settle(r)
    assert handled == []
    assert "20 MB" in events_of("chat.message")[-1]["text"]


@pytest.mark.anyio
async def test_failure_logs_and_apologises(respx_mock, make_runner, monkeypatch, caplog):
    def broken(inbound):
        raise OSError("disk full")

    monkeypatch.setattr(core, "handle", broken)
    send = respx_mock.post(f"{API}/sendMessage").mock(return_value=ok())
    r = make_runner()
    r.dispatch([text_update(1, "hi")])
    await settle(r)
    assert "telegram update failed" in caplog.text
    assert sent(send)[0]["chat_id"] == "42" and "Sorry" in sent(send)[0]["text"]


@pytest.mark.anyio
async def test_one_chat_in_order_other_chats_concurrent(make_runner, monkeypatch):
    order = []
    gate = threading.Event()

    def slow(inbound):
        order.append(("start", inbound.text))
        if inbound.text == "a1":
            gate.wait(2)
        order.append(("end", inbound.text))
        return []

    monkeypatch.setattr(core, "handle", slow)
    r = make_runner()
    r.dispatch([text_update(1, "a1"), text_update(2, "a2"), text_update(3, "b1", chat_id=7)])
    for _ in range(100):
        if ("end", "b1") in order:
            break
        await asyncio.sleep(0.01)
    assert ("end", "b1") in order and ("start", "a2") not in order
    gate.set()
    await settle(r)
    assert order.index(("end", "a1")) < order.index(("start", "a2"))


@pytest.mark.anyio
async def test_sender_sends_telegram_replies_fast(respx_mock, make_runner, db, shop):
    shop.telegram_chat_id = "42"
    db.commit()
    times = []

    def record(request):
        times.append(time.perf_counter())
        return ok({"message_id": 1})

    send = respx_mock.post(f"{API}/sendMessage").mock(side_effect=record)
    bus.bind_loop(asyncio.get_running_loop())
    r = make_runner()
    task = asyncio.create_task(r.send_forever())
    await asyncio.sleep(0)
    reply = Reply("<b>ORS</b> 40", [[Button("Find vendors", action="vendors.find:3")]])
    outbox.deliver(db, shop, [reply])
    outbox.deliver(db, shop, [Reply("web only")], channel="web")
    committed = time.perf_counter()
    db.commit()
    for _ in range(100):
        if send.calls:
            break
        await asyncio.sleep(0.005)
    await settle(r)
    task.cancel()
    assert sent(send) == [
        {
            "chat_id": "42",
            "text": "<b>ORS</b> 40",
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {
                "inline_keyboard": [[{"text": "Find vendors", "callback_data": "vendors.find:3"}]]
            },
        }
    ]
    print(f"event committed -> sendMessage: {(times[0] - committed) * 1000:.1f} ms")
    assert (times[0] - committed) * 1000 < 300


def multipart(call) -> dict[str, str]:
    """Form fields of a multipart request (the photo part excluded)."""
    body = call.request.content.decode("latin-1")
    fields = {}
    for part in body.split("--" + call.request.headers["content-type"].split("boundary=")[1]):
        head, _, value = part.partition("\r\n\r\n")
        if 'name="' in head and "filename=" not in head:
            fields[head.split('name="')[1].split('"')[0]] = value.rstrip("\r\n")
    return fields


@pytest.mark.anyio
async def test_image_reply_sent_as_photo_with_caption_and_fallbacks(respx_mock, make_runner):
    png = b"\x89PNG\r\n\x1a\nfake"
    image = "data:image/png;base64," + base64.b64encode(png).decode()
    rejected = httpx.Response(
        400, json={"ok": False, "error_code": 400, "description": "Bad Request: BUTTON_URL_INVALID"}
    )
    photo = respx_mock.post(f"{API}/sendPhoto").mock(side_effect=[rejected, ok(), ok()])
    send = respx_mock.post(f"{API}/sendMessage").mock(return_value=ok())
    r = make_runner()
    button = {"text": "See forecast", "url": "http://localhost:5173/forecasts?shop=1"}
    await r.send_photo("42", {"text": "<b>Ready</b>", "buttons": [[button]], "image": image})
    assert len(photo.calls) == 2 and not send.calls
    retry = multipart(photo.calls[1])
    assert retry["chat_id"] == "42" and retry["parse_mode"] == "HTML"
    assert (
        retry["caption"] == "<b>Ready</b>\n\nSee forecast: http://localhost:5173/forecasts?shop=1"
    )
    assert json.loads(retry["reply_markup"]) == {"remove_keyboard": True}
    assert png in photo.calls[1].request.content

    long = {"text": "x" * 1500, "buttons": [], "image": image}
    await r.send_photo("42", long)
    assert "caption" not in multipart(photo.calls[2]) and sent(send)[0]["text"] == "x" * 1500


@pytest.mark.anyio
async def test_unpersisted_apology_uses_payload_chat_id(respx_mock, make_runner):
    send = respx_mock.post(f"{API}/sendMessage").mock(return_value=ok())
    r = make_runner()
    event = {
        "id": None,
        "type": "chat.message",
        "shop_id": None,
        "payload": {"direction": "out", "channel": "telegram", "text": "sorry", "chat_id": "9"},
    }
    await r.send(event)
    assert sent(send)[0]["chat_id"] == "9"


@pytest.mark.anyio
async def test_rejected_upi_button_resent_as_text(respx_mock, make_runner):
    rejected = httpx.Response(
        400,
        json={
            "ok": False,
            "error_code": 400,
            "description": "Bad Request: inline keyboard button URL 'upi://pay?pa=a@ybl' "
            "is invalid: Unsupported URL protocol",
        },
    )
    send = respx_mock.post(f"{API}/sendMessage").mock(side_effect=[rejected, ok()])
    r = make_runner()
    payload = {
        "text": "Pay Ram",
        "buttons": [
            [{"text": "Pay ₹10.00", "url": "upi://pay?pa=a@ybl"}],
            [{"text": "Paid", "action": "quotes.paid:1"}],
        ],
    }
    res = await r.send_message("42", payload)
    assert res["ok"]
    retry = sent(send)[1]
    assert retry["text"] == "Pay Ram\n\nPay ₹10.00: upi://pay?pa=a@ybl"
    assert retry["reply_markup"] == {
        "inline_keyboard": [[{"text": "Paid", "callback_data": "quotes.paid:1"}]]
    }


@pytest.mark.anyio
async def test_bad_html_resent_plain_and_429_honoured(respx_mock, make_runner, monkeypatch):
    monkeypatch.setattr(client, "MAX_RETRY_AFTER_S", 0.01)
    limited = httpx.Response(
        429, json={"ok": False, "error_code": 429, "parameters": {"retry_after": 5}}
    )
    bad = httpx.Response(
        400,
        json={"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities"},
    )
    send = respx_mock.post(f"{API}/sendMessage").mock(side_effect=[limited, bad, ok()])
    res = await make_runner().send_message("42", {"text": "<b>x &amp; y", "buttons": []})
    assert res["ok"] and len(send.calls) == 3
    last = sent(send)[2]
    assert last["text"] == "x & y" and "parse_mode" not in last


@pytest.mark.anyio
async def test_token_never_logged(respx_mock, make_runner, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    respx_mock.post(f"{API}/getFile").mock(side_effect=httpx.ConnectError(f"boom {API}/getFile"))
    respx_mock.post(f"{API}/sendMessage").mock(
        return_value=httpx.Response(
            400,
            json={
                "ok": False,
                "error_code": 400,
                "description": f"echo {API}/x wa.me/919812345678",
            },
        )
    )
    r = make_runner()
    assert await r.bot.download("f1", max_bytes=100) is None
    await r.send_message("42", {"text": "hi"})
    assert "telegram" in caplog.text and "AAH-secret_token" not in caplog.text
    assert "bot<redacted>" in caplog.text and "wa.me/…5678" in caplog.text
    assert "98123" not in caplog.text


def test_status_endpoint(client, shop, db, respx_mock, monkeypatch):
    monkeypatch.setitem(runner.status, "bot_username", None)
    assert client.get("/api/telegram/status").json() == {
        "enabled": False,
        "bot_username": None,
        "linked": False,
    }
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", TOKEN)
    shop.telegram_chat_id = "42"
    db.commit()
    respx_mock.post(f"{API}/getMe").mock(
        side_effect=[
            httpx.Response(
                429, json={"ok": False, "error_code": 429, "parameters": {"retry_after": 60}}
            ),
            ok({"username": "Dukaan67bot"}),
        ]
    )
    started = time.perf_counter()
    assert client.get("/api/telegram/status").json()["bot_username"] is None
    assert time.perf_counter() - started < 1  # no retry_after wait on the request path
    for _ in range(2):
        body = client.get("/api/telegram/status").json()
        assert body == {"enabled": True, "bot_username": "Dukaan67bot", "linked": True}
    assert respx_mock.routes[-1].call_count == 2


def test_startup_hook_idle_without_token():
    asyncio.run(asyncio.wait_for(runner.run_bot(), 1))  # returns at once; no request is made


@pytest.mark.anyio
async def test_start_update_to_onboarding_reply_end_to_end(respx_mock, make_runner):
    times = []

    def record(request):
        times.append(time.perf_counter())
        return ok({"message_id": 1})

    send = respx_mock.post(f"{API}/sendMessage").mock(side_effect=record)
    bus.bind_loop(asyncio.get_running_loop())
    r = make_runner()
    task = asyncio.create_task(r.send_forever())
    await asyncio.sleep(0)
    received = time.perf_counter()
    r.dispatch([text_update(1, "/start")])
    for _ in range(200):
        if send.calls:
            break
        await asyncio.sleep(0.005)
    await settle(r)
    task.cancel()
    welcome, language = sent(send)
    assert welcome["chat_id"] == "42" and "नमस्ते" in welcome["text"]
    assert language["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "onb.lang:hi"
    print(f"/start -> sendMessage (real core): {(times[0] - received) * 1000:.1f} ms")
