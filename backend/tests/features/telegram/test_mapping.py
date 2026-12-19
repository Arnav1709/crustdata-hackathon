import pytest

from app.features.telegram import mapping

CHAT = {"id": 42, "type": "private"}
SENDER = {"id": 42, "first_name": "Priya"}


def message(**fields):
    return {"update_id": 1, "message": {"message_id": 7, "chat": CHAT, "from": SENDER, **fields}}


CASES = [
    (message(text="PCM 12 bika"), {"kind": "text", "text": "PCM 12 bika"}),
    (message(text="/start demo"), {"kind": "command", "text": "/start demo"}),
    (
        message(voice={"file_id": "v1", "file_size": 13000, "mime_type": "audio/ogg"}),
        {"kind": "voice", "telegram_file_id": "v1", "filename": "voice.ogg"},
    ),
    (
        message(audio={"file_id": "a1", "mime_type": "audio/mpeg"}),
        {"kind": "audio", "filename": "audio.mp3"},
    ),
    (
        message(
            document={"file_id": "d1", "file_name": "stock.pdf", "mime_type": "application/pdf"},
            caption="opening stock",
        ),
        {"kind": "document", "filename": "stock.pdf", "text": "opening stock"},
    ),
    (
        message(document={"file_id": "d2", "file_name": "reg.png", "mime_type": "image/png"}),
        {"kind": "photo", "filename": "reg.png"},
    ),
    (
        message(
            photo=[
                {"file_id": "small", "width": 90, "height": 120},
                {"file_id": "big", "width": 960, "height": 1280, "file_size": 99000},
                {"file_id": "mid", "width": 320, "height": 427},
            ],
            media_group_id="g1",
        ),
        {"kind": "photo", "telegram_file_id": "big", "media_group_id": "g1", "file_size": 99000},
    ),
    (
        message(contact={"phone_number": "919812345678", "user_id": 42}),
        {"kind": "contact", "phone": "919812345678"},
    ),
    (
        message(contact={"phone_number": "919800000001", "user_id": 99}),
        {"kind": "contact", "phone": None},
    ),
    (message(contact={"phone_number": "919800000001"}), {"kind": "contact", "phone": None}),
    (
        message(location={"latitude": 21.14, "longitude": 79.08}),
        {"kind": "location", "lat": 21.14, "lng": 79.08},
    ),
    (
        message(text="PCM 14.5 kal", forward_origin={"type": "user", "date": 1}),
        {"kind": "text", "forwarded": True},
    ),
    (message(text="old style", forward_date=1), {"forwarded": True}),
    (
        {
            "update_id": 2,
            "callback_query": {
                "id": "cb1",
                "from": SENDER,
                "data": "onb.type:kirana",
                "message": {"message_id": 8, "chat": CHAT},
            },
        },
        {"kind": "callback", "action": "onb.type:kirana", "callback_id": "cb1"},
    ),
]


@pytest.mark.parametrize(("update", "expected"), CASES)
def test_update_to_inbound(update, expected):
    incoming = mapping.to_inbound(update)
    assert incoming.inbound.channel == "telegram" and incoming.inbound.chat_id == "42"
    for field, value in expected.items():
        source = incoming if field in ("filename", "file_size", "callback_id") else incoming.inbound
        assert getattr(source, field) == value, field


@pytest.mark.parametrize(
    "update",
    [
        {"update_id": 3, "edited_message": {"chat": CHAT, "text": "x"}},
        message(sticker={"file_id": "s"}),
        {"update_id": 4, "message": {"chat": {"id": -5, "type": "group"}, "text": "hi"}},
        {"update_id": 5, "callback_query": {"id": "c", "data": "x"}},
    ],
)
def test_ignored_updates(update):
    assert mapping.to_inbound(update) is None


def test_inline_buttons_and_callback_limit():
    payload = {
        "text": "<b>Low stock</b>",
        "buttons": [
            [{"text": "Find vendors", "action": "vendors.find:12"}],
            [{"text": "Ask", "url": "https://wa.me/919800000001?text=hi"}],
            [{"text": "Too long", "action": "x." + "a" * 70}],
        ],
    }
    params = mapping.message_params("42", payload)
    assert params["parse_mode"] == "HTML" and params["text"] == "<b>Low stock</b>"
    assert params["reply_markup"] == {
        "inline_keyboard": [
            [{"text": "Find vendors", "callback_data": "vendors.find:12"}],
            [{"text": "Ask", "url": "https://wa.me/919800000001?text=hi"}],
        ]
    }


def test_request_buttons_make_one_time_keyboard():
    payload = {
        "text": "Share",
        "buttons": [
            [{"text": "Number", "request": "contact"}, {"text": "Where", "request": "location"}]
        ],
    }
    assert mapping.message_params("42", payload)["reply_markup"] == {
        "keyboard": [
            [
                {"text": "Number", "request_contact": True},
                {"text": "Where", "request_location": True},
            ]
        ],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }
    assert mapping.message_params("42", {"text": "x", "buttons": []})["reply_markup"] == {
        "remove_keyboard": True
    }


def test_links_as_text_and_plain_text():
    payload = {
        "text": "Pay Ram & Sons",
        "buttons": [
            [{"text": "Pay ₹10.00", "url": "upi://pay?pa=ram@ybl&am=10.00&cu=INR"}],
            [{"text": "Paid", "action": "quotes.paid:3"}],
        ],
    }
    fixed = mapping.links_as_text(payload)
    assert (
        fixed["text"]
        == "Pay Ram & Sons\n\nPay ₹10.00: upi://pay?pa=ram@ybl&amp;am=10.00&amp;cu=INR"
    )
    assert fixed["buttons"] == [[{"text": "Paid", "action": "quotes.paid:3"}]]
    assert mapping.plain_text({"text": "<b>A &amp; B</b>"})["text"] == "A & B"
    assert mapping.is_url_rejected(
        "Bad Request: inline keyboard button URL 'upi://pay' is invalid: Unsupported URL protocol"
    )
    assert mapping.is_url_rejected("Bad Request: BUTTON_URL_INVALID")
    assert not mapping.is_url_rejected("Bad Request: chat not found")
