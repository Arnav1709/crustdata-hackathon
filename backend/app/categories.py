"""Product category slugs shared by every feature."""

import re

from rapidfuzz import fuzz, process

_PHARMA = ["Pharmaceutical Manufacturing", "Wholesale Drugs and Sundries", "pharma distributor"]
_HEALTH = ["Personal Care Product Manufacturing", "Retail Health and Personal Care Products"]
_FOOD = ["Food and Beverage Manufacturing", "Wholesale Food and Beverage", "FMCG distributor"]

CATEGORIES: dict[str, dict] = {
    "fever_pain": {"en": "Fever & pain", "hi": "बुखार और दर्द", "industry_keywords": _PHARMA},
    "cold_cough": {"en": "Cold & cough", "hi": "सर्दी-खांसी", "industry_keywords": _PHARMA},
    "ors_hydration": {"en": "ORS & hydration", "hi": "ओआरएस", "industry_keywords": _PHARMA},
    "antibiotics": {"en": "Antibiotics", "hi": "एंटीबायोटिक", "industry_keywords": _PHARMA},
    "antiallergy": {"en": "Anti-allergy", "hi": "एलर्जी", "industry_keywords": _PHARMA},
    "digestive": {"en": "Digestive", "hi": "पाचन", "industry_keywords": _PHARMA},
    "diabetes": {"en": "Diabetes", "hi": "मधुमेह", "industry_keywords": _PHARMA},
    "cardiac_bp": {"en": "Heart & BP", "hi": "दिल और बीपी", "industry_keywords": _PHARMA},
    "vitamins": {"en": "Vitamins", "hi": "विटामिन", "industry_keywords": _PHARMA},
    "skin_care": {"en": "Skin care", "hi": "त्वचा देखभाल", "industry_keywords": _PHARMA + _HEALTH},
    "first_aid": {
        "en": "First aid",
        "hi": "प्राथमिक उपचार",
        "industry_keywords": _PHARMA + ["Medical Equipment Manufacturing"],
    },
    "baby_care": {"en": "Baby care", "hi": "शिशु देखभाल", "industry_keywords": _HEALTH},
    "mosquito_repellent": {
        "en": "Mosquito repellent",
        "hi": "मच्छर भगाने वाले",
        "industry_keywords": ["Chemical Manufacturing", "Wholesale Chemical and Allied Products"],
    },
    "personal_care": {"en": "Personal care", "hi": "व्यक्तिगत देखभाल", "industry_keywords": _HEALTH},
    "staples": {"en": "Staples", "hi": "राशन", "industry_keywords": _FOOD},
    "beverages": {"en": "Beverages", "hi": "पेय", "industry_keywords": _FOOD},
    "snacks": {"en": "Snacks", "hi": "नमकीन-स्नैक्स", "industry_keywords": _FOOD},
    "dairy": {
        "en": "Dairy",
        "hi": "डेयरी",
        "industry_keywords": ["Dairy Product Manufacturing", "Wholesale Food and Beverage"],
    },
    "household": {
        "en": "Household",
        "hi": "घरेलू सामान",
        "industry_keywords": ["Household Products Manufacturing", "Wholesale"],
    },
    "rainwear": {
        "en": "Rainwear",
        "hi": "बरसाती",
        "industry_keywords": [
            "Wholesale Apparel and Sewing Supplies",
            "Retail Apparel and Fashion",
        ],
    },
    "other": {"en": "Other", "hi": "अन्य", "industry_keywords": ["Wholesale"]},
}

_SYNONYMS: dict[str, list[str]] = {
    "fever_pain": [
        "analgesic",
        "antipyretic",
        "painkiller",
        "pain relief",
        "fever",
        "paracetamol",
        "nsaid",
        "headache",
        "dolo",
        "crocin",
        "ibuprofen",
        "pain",
    ],
    "cold_cough": ["cough", "cold", "flu", "syrup", "expectorant", "lozenge", "respiratory"],
    "ors_hydration": ["ors", "electrolyte", "hydration", "rehydration", "glucose", "electral"],
    "antibiotics": ["antibiotic", "antibacterial", "anti infective", "amoxicillin", "azithromycin"],
    "antiallergy": ["allergy", "antihistamine", "anti allergic", "cetirizine", "levocetirizine"],
    "digestive": ["digestion", "antacid", "gastro", "gastric", "laxative", "acidity"],
    "diabetes": ["diabetic", "antidiabetic", "insulin", "metformin"],
    "cardiac_bp": [
        "cardiac",
        "cardio",
        "heart",
        "bp",
        "hypertension",
        "blood pressure",
        "cardiovascular",
    ],
    "vitamins": ["vitamin", "supplement", "multivitamin", "nutraceutical", "calcium", "zinc"],
    "skin_care": ["skin", "derma", "dermatology", "cream", "ointment", "lotion", "antifungal"],
    "first_aid": ["first aid", "bandage", "antiseptic", "dressing", "surgical", "cotton"],
    "baby_care": ["baby", "infant", "diaper", "kids"],
    "mosquito_repellent": ["mosquito", "repellent", "insect", "coil", "odomos", "good knight"],
    "personal_care": [
        "personal",
        "toiletries",
        "soap",
        "shampoo",
        "toothpaste",
        "hygiene",
        "cosmetic",
    ],
    "staples": [
        "grocery",
        "groceries",
        "atta",
        "rice",
        "dal",
        "pulses",
        "oil",
        "flour",
        "sugar",
        "grains",
        "spices",
        "masala",
        "ration",
    ],
    "beverages": ["beverage", "drink", "drinks", "juice", "soft drink", "tea", "coffee", "water"],
    "snacks": ["snack", "biscuit", "biscuits", "namkeen", "chips", "confectionery", "chocolate"],
    "dairy": ["milk", "curd", "paneer", "butter", "ghee", "cheese"],
    "household": ["household", "detergent", "cleaning", "cleaner", "home care", "utensil"],
    "rainwear": ["raincoat", "umbrella", "rain"],
    "other": ["misc", "miscellaneous", "general", "others"],
}

_LOOKUP: dict[str, str] = {}
for _slug, _info in CATEGORIES.items():
    for _term in [_slug, _slug.replace("_", " "), _info["en"], _info["hi"], *_SYNONYMS[_slug]]:
        _LOOKUP[re.sub(r"[^\w\s]", " ", _term.lower()).strip()] = _slug


def to_slug(text: str | None) -> str:
    """Free-text category (file column, LLM output) to a slug; 'other' when unsure."""
    if not text:
        return "other"
    key = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()
    if key in _LOOKUP:
        return _LOOKUP[key]
    for word in key.split():
        if word in _LOOKUP:
            return _LOOKUP[word]
    best = process.extractOne(key, _LOOKUP.keys(), scorer=fuzz.WRatio, score_cutoff=88)
    return _LOOKUP[best[0]] if best else "other"
