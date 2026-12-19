from datetime import date, timedelta

from app import stock
from app.agent.registry import handler
from app.agent.types import Ctx, Reply
from app.config import settings
from app.models import Shop


def test_health_reports_integrations(client, monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "x")
    body = client.get("/api/health").json()
    assert body["ok"] is True and body["demo_mode"] is False
    assert body["integrations"] == {
        "telegram": False,
        "groq": True,
        "gemini": False,
        "sarvam": False,
        "crustdata": False,
        "whatsapp": False,
    }


def test_text_message_gets_help_reply(client, shop):
    resp = client.post(
        "/api/chat/messages", json={"text": "namaste"}, headers={"X-Shop-Id": str(shop.id)}
    )
    assert resp.status_code == 200
    messages = resp.json()["messages"]
    assert [m["payload"]["direction"] for m in messages] == ["in", "out"]
    assert "StockSense" in messages[1]["payload"]["text"]
    history = client.get("/api/chat/messages", params={"shop_id": shop.id}).json()
    assert [m["id"] for m in history] == [m["id"] for m in messages]


def test_slash_text_is_a_command(client, shop):
    messages = client.post("/api/chat/messages", json={"text": "/help"}).json()["messages"]
    assert messages[0]["payload"]["kind"] == "command"


def test_upload_saves_file_and_sets_kind(client, shop):
    seen = []

    @handler(name="t.files", kinds={"document", "photo", "voice", "audio"}, priority=1)
    def files(ctx: Ctx):
        seen.append((ctx.inbound.kind, ctx.inbound.file, ctx.inbound.text))
        return [Reply("got it")]

    cases = [
        ({"file": ("stock list.pdf", b"%PDF-1.4", "application/pdf")}, {}, "document"),
        ({"file": ("register.jpg", b"\xff\xd8", "image/jpeg")}, {"caption": "page 1"}, "photo"),
        ({"file": ("note.webm", b"webm", "audio/webm")}, {"as_voice": "true"}, "voice"),
        ({"file": ("song.ogg", b"ogg", "audio/ogg")}, {}, "audio"),
    ]
    for files_, data, kind in cases:
        resp = client.post("/api/chat/upload", files=files_, data=data)
        assert resp.status_code == 200
        assert seen[-1][0] == kind
    kind, stored, caption = seen[1]
    assert caption == "page 1"
    assert stored.path.read_bytes() == b"\xff\xd8"
    assert stored.path.parent.parent == settings.DATA_DIR / "uploads"
    assert stored.path.name.endswith("-register.jpg") and stored.mime == "image/jpeg"
    assert (
        client.post("/api/chat/upload", files=cases[0][0]).json()["messages"][0]["payload"][
            "file_name"
        ]
        == "stock list.pdf"
    )


def test_upload_size_limit(client, shop, monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    big = b"x" * (1024 * 1024 + 1)
    resp = client.post("/api/chat/upload", files={"file": ("big.csv", big, "text/csv")})
    assert resp.status_code == 413
    assert not list((settings.DATA_DIR / "uploads").glob("*/*-big.csv"))


def test_action_dispatches_callback(client, shop):
    @handler(name="t.never", kinds={"callback"}, priority=1)
    def never(ctx: Ctx):
        return [Reply("handlers do not see callbacks")]

    messages = client.post("/api/chat/action", json={"action": "x.y:1"}).json()["messages"]
    assert messages[0]["payload"]["kind"] == "callback"
    assert messages[1]["payload"]["text"] == "यह बटन अब काम नहीं करता।"


def test_shop_selection_and_404(client, db):
    assert client.get("/api/shop").status_code == 404
    first = Shop(name="First")
    demo = Shop(name="Demo", is_demo=True)
    db.add_all([first, demo])
    db.commit()
    assert client.get("/api/shop").json()["name"] == "Demo"
    assert client.get("/api/shop", headers={"X-Shop-Id": str(first.id)}).json()["name"] == "First"
    assert client.get("/api/shop", params={"shop_id": 999}).status_code == 404


def test_create_and_patch_shop(client, db, shop):
    created = client.post("/api/shops", json={"name": "New Kirana"}).json()
    assert (created["onboarding_step"], created["telegram_linked"]) == ("name", False)
    patched = client.patch(
        "/api/shop",
        json={"city": "Pune", "language": "en"},
        headers={"X-Shop-Id": str(created["id"])},
    )
    assert patched.json()["city"] == "Pune"
    assert client.patch("/api/shop", json={"language": "fr"}).status_code == 422
    dup = client.patch(
        "/api/shop", json={"phone": shop.phone}, headers={"X-Shop-Id": str(created["id"])}
    )
    assert dup.status_code == 409
    assert {s["name"] for s in client.get("/api/shops").json()} == {shop.name, "New Kirana"}


def test_products_with_expiry_rollup(client, db, shop, make_product):
    p = make_product(name="ORS sachets", stock_qty=40)
    make_product(name="Cetirizine 10mg")
    today = date.today()
    stock.add_batch(db, p, 10, expiry=today + timedelta(days=5))
    stock.add_batch(db, p, 30, expiry=today + timedelta(days=200))
    stock.add_batch(db, p, 0, expiry=today - timedelta(days=1))
    db.commit()
    rows = client.get("/api/products").json()
    assert [r["name"] for r in rows] == ["Cetirizine 10mg", "ORS sachets"]
    ors = rows[1]
    assert ors["nearest_expiry"] == (today + timedelta(days=5)).isoformat()
    assert ors["expiring_30d_qty"] == 10
    assert ors["days_to_stockout"] is None and ors["lead_time_days"] == 3
    assert rows[0]["nearest_expiry"] is None and rows[0]["expiring_30d_qty"] == 0


def test_patch_blank_strings(client, db, shop):
    other = client.post("/api/shops", json={"name": "Two"}).json()
    headers = {"X-Shop-Id": str(other["id"])}
    resp = client.patch(
        "/api/shop",
        json={"phone": "", "city": " ", "language": "", "shop_type": ""},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert (body["phone"], body["city"], body["language"], body["shop_type"]) == (
        None,
        None,
        "hi",
        None,
    )
