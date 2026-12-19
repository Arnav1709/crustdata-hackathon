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
    "text", ["namaste", "?", "PCM 12", "aaj do vicks bike", "ORS 0 bika", "ORS 20000 aaye", ""]
)
def test_rules_defer_to_llm(text):
    assert rule_parse(text) is None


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
