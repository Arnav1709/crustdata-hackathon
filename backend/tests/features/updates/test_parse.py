import pytest

from app.features.updates.parse import clean, rule_parse


def items(text):
    parsed = rule_parse(text)
    assert parsed and parsed["intent"] == "update", parsed
    return [(i["product_text"], i["quantity"], i["kind"]) for i in parsed["items"]]


def question(text):
    parsed = rule_parse(text)
    assert parsed and parsed["intent"] == "question", parsed
    return parsed["question"]["type"], parsed["question"]["product_text"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("20 strips ORS aaye", [("ors", 20, "received")]),
        ("PCM 12, ORS 8 bika", [("pcm", 12, "sold"), ("ors", 8, "sold")]),
        (
            "aaj PCM 12 ORS 8 aur cetrizine 5 bika",
            [("pcm", 12, "sold"), ("ors", 8, "sold"), ("cetrizine", 5, "sold")],
        ),
        ("पीसीएम १२ और ओआरएस 8 बिका", [("pisiem", 12, "sold"), ("oares", 8, "sold")]),
        ("Paracetamol 500mg 12 bika", [("paracetamol 500", 12, "sold")]),
        ("Dolo 650 ke 10 patte bike", [("dolo 650", 10, "sold")]),
        ("PCM 12 bika, ORS 20 aaya", [("pcm", 12, "sold"), ("ors", 20, "received")]),
        ("O.R.S. 8 sold", [("ors", 8, "sold")]),
        ("aaj do vicks aur teen digene bike", [("vicks", 2, "sold"), ("digene", 3, "sold")]),
        ("पीसीएम बारह, ओआरएस आठ बिका", [("pisiem", 12, "sold"), ("oares", 8, "sold")]),
        ("do sau ORS aaye", [("ors", 200, "received")]),
        (
            "bees strip ORS aur pachas Dolo aaye",
            [("ors", 20, "received"), ("dolo", 50, "received")],
        ),
    ],
)
def test_rule_updates(text, expected):
    assert items(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("ORS ka kitna stock hai?", ("stock_of", "ors")),
        ("ओआरएस का कितना स्टॉक है", ("stock_of", "oares")),
        ("Paracetamol 500 kitna bacha", ("stock_of", "paracetamol 500")),
        ("kya khatam hone wala hai?", ("runs_out", None)),
        ("kya expire hone wala hai", ("expiring", None)),
        ("aaj ki sale", ("today_sales", None)),
        ("आज की बिक्री कितनी हुई", ("today_sales", None)),
    ],
)
def test_rule_questions(text, expected):
    assert question(text) == expected


@pytest.mark.parametrize(
    "text",
    ["namaste", "?", "ORS?", "PCM 12", "ORS 0 bika", "ORS 20000 aaye", "", "PCM 2.5 bika"]
    + ["ORS 1,5 aaye", "Dolo 0.5 patta bika"],
)
def test_rules_defer_to_llm(text):
    assert rule_parse(text) is None


@pytest.mark.parametrize("text", ["what can you do?", "kya kar sakte ho", "क्या कर सकते हो", "help"])
def test_help_requests_are_other(text):
    assert rule_parse(text)["intent"] == "other"


def test_clean_validates_llm_output():
    data = {
        "intent": "update",
        "items": [
            {"product_text": " ORS ", "quantity": "8", "kind": "received", "unit": "sachet"},
            {"product_text": "PCM", "quantity": 0},
            {"product_text": "PCM", "quantity": 10_001},
            {"product_text": "PCM", "quantity": True},
            {"product_text": "", "quantity": 3},
            "junk",
            {"product_text": "Dolo", "quantity": 2.5, "kind": "delete everything"},
        ],
    }
    assert clean(data)["items"] == [
        {"product_text": "ORS", "quantity": 8.0, "unit": "sachet", "kind": "received"},
        {"product_text": "Dolo", "quantity": 2.5, "unit": None, "kind": "sold"},
    ]
    assert clean({"intent": "update", "items": []}) is None
    assert clean(["not", "a", "dict"]) is None
    assert clean({"intent": "question", "question": {"type": "drop_table"}})["intent"] == "other"
    assert clean({"intent": "question", "question": {"type": "runs_out"}})["question"] == {
        "type": "runs_out",
        "product_text": None,
    }


@pytest.mark.parametrize(
    "text, intent, name",
    [
        ("महेश का ऑर्डर आज आने वाला था लेकिन नहीं आया, उसे मैसेज कर दो", "vendor_followup", "mahesh"),
        ("Mahesh ko yaad dilao", "vendor_followup", "mahesh"),
        ("order abhi tak nahi aaya", "vendor_followup", None),
        ("Mahesh ka order kab aayega", "vendor_followup", "mahesh"),
        ("The order from Mahesh has not come yet", "vendor_followup", "mahesh"),
        ("महेश का माल आ गया", "order_received", "mahesh"),
        ("Mahesh ka order aa gaya", "order_received", "mahesh"),
        ("Gupta ji ka saman mil gaya", "order_received", "gupta"),
        ("Got the delivery from Mahesh", "order_received", "mahesh"),
    ],
)
def test_rule_order_intents(text, intent, name):
    parsed = rule_parse(text)
    assert (parsed["intent"], parsed["vendor_name"], parsed["items"]) == (intent, name, [])


@pytest.mark.parametrize("text", ["ORS 20 aaya", "Mahesh ka 20 PCM aaya", "kya reorder karna hai"])
def test_quantities_or_questions_are_not_order_commands(text):
    assert (rule_parse(text) or {}).get("intent") not in ("vendor_followup", "order_received")


def test_clean_order_intents():
    assert clean({"intent": "order_received", "vendor_name": " महेश ", "items": [1]}) == {
        "intent": "order_received",
        "items": [],
        "question": None,
        "vendor_name": "महेश",
    }
    assert clean({"intent": "vendor_followup", "vendor_name": 5})["vendor_name"] is None
