def test_help_command_bilingual(chat, inbound, db, shop):
    hindi = chat(inbound("command", text="/help"))[1]["payload"]["text"]
    assert "स्टॉक" in hindi
    shop.language = "en"
    db.commit()
    english = chat(inbound("command", text="/help@Dukaan67bot"))[1]["payload"]["text"]
    assert english.startswith("<b>StockSense</b>")


def test_fallback_answers_any_message(chat, inbound):
    for kind in ("text", "photo", "location"):
        assert len(chat(inbound(kind, text="?"))) == 2


def test_unknown_command_gets_help(chat, inbound):
    assert "StockSense" in chat(inbound("command", text="/whatever"))[1]["payload"]["text"]
