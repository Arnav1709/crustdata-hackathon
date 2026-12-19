"""Product-name normalisation and matching (exact → alias → fuzzy)."""

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Product, ProductAlias

PACK_WORDS = {
    "mg",
    "ml",
    "tab",
    "tabs",
    "tablet",
    "tablets",
    "strip",
    "strips",
    "cap",
    "caps",
    "capsule",
    "capsules",
    "syrup",
    "pcs",
    "pc",
    "pack",
    "packs",
    "sachet",
    "sachets",
}

_CONSONANTS = {
    "क": "k",
    "ख": "kh",
    "ग": "g",
    "घ": "gh",
    "ङ": "n",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "झ": "jh",
    "ञ": "n",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ढ": "dh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "प": "p",
    "फ": "ph",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "र": "r",
    "ल": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
}
_NUKTA = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "r", "ढ": "rh", "फ": "f"}
_VOWELS = {
    "अ": "a",
    "आ": "a",
    "इ": "i",
    "ई": "i",
    "उ": "u",
    "ऊ": "u",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
    "ऋ": "ri",
    "ऑ": "o",
}
_MATRAS = {
    "ा": "a",
    "ि": "i",
    "ी": "i",
    "ु": "u",
    "ू": "u",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
    "ृ": "ri",
    "ॉ": "o",
    "ॅ": "e",
}
_SIGNS = {"ं": "n", "ँ": "n", "ः": "h"}
_VIRAMA, _NUKTA_SIGN = "्", "़"


def transliterate(text: str) -> str:
    """Rough Devanagari → Latin; deterministic so aliases normalise the same way every time."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in _CONSONANTS:
            latin = _CONSONANTS[ch]
            if i + 1 < n and text[i + 1] == _NUKTA_SIGN:
                latin = _NUKTA.get(ch, latin)
                i += 1
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt in _MATRAS:
                out.append(latin + _MATRAS[nxt])
                i += 1
            elif nxt == _VIRAMA:
                out.append(latin)
                i += 1
            elif nxt in _CONSONANTS or nxt in _SIGNS:
                out.append(latin + "a")
            else:  # word-final schwa is silent
                out.append(latin)
        elif ch in _VOWELS:
            out.append(_VOWELS[ch])
        elif ch in _MATRAS:
            out.append(_MATRAS[ch])
        elif ch in _SIGNS:
            out.append(_SIGNS[ch])
        elif "०" <= ch <= "९":
            out.append(str(ord(ch) - ord("०")))
        elif ch not in (_VIRAMA, _NUKTA_SIGN):
            out.append(ch)
        i += 1
    return "".join(out)


def normalize(text: str | None) -> str:
    """Lowercase Latin, no punctuation or pack words: 'Paracetamol 500mg' → 'paracetamol 500'."""
    s = transliterate((text or "").lower())
    s = re.sub(r"[^\w\s]|_", " ", s)
    s = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", s)
    return " ".join(w for w in s.split() if w not in PACK_WORDS)


@dataclass
class Match:
    product: Product | None
    score: float
    method: str  # exact / alias / fuzzy / none
    candidates: list[tuple[Product, float]] = field(default_factory=list)


def match_product(db: Session, shop_id: int, text: str, *, threshold: int = 88) -> Match:
    norm = normalize(text)
    products = list(db.scalars(select(Product).where(Product.shop_id == shop_id)))
    if not norm or not products:
        return Match(None, 0, "none")
    by_id = {p.id: p for p in products}
    names = {p.id: normalize(p.name) for p in products}
    for pid, name in names.items():
        if name == norm:
            return Match(by_id[pid], 100, "exact", [(by_id[pid], 100)])
    aliases = list(
        db.execute(
            select(ProductAlias.alias, ProductAlias.product_id).where(
                ProductAlias.shop_id == shop_id
            )
        )
    )
    for alias, pid in aliases:
        if alias == norm and pid in by_id:
            return Match(by_id[pid], 100, "alias", [(by_id[pid], 100)])

    best: dict[int, float] = {}
    choices = [(pid, name) for pid, name in names.items()]
    choices += [(pid, alias) for alias, pid in aliases if pid in by_id]
    for _, score, idx in process.extract(
        norm, [c[1] for c in choices], scorer=fuzz.WRatio, limit=None
    ):
        pid = choices[idx][0]
        best[pid] = max(best.get(pid, 0), score)
    ranked = sorted(best.items(), key=lambda kv: -kv[1])[:3]
    candidates = [(by_id[pid], round(score, 1)) for pid, score in ranked]
    nums = re.findall(r"\d+", norm)
    for pid, score in ranked:
        other = re.findall(r"\d+", names[pid])
        # Fuzzy rates "Paracetamol 650" vs "Paracetamol 500mg" at 93; never merge strengths.
        if score >= threshold and not (nums and other and nums != other):
            return Match(by_id[pid], round(score, 1), "fuzzy", candidates)
    return Match(None, candidates[0][1] if candidates else 0, "none", candidates)


def save_alias(db: Session, shop_id: int, alias: str, product_id: int) -> None:
    norm = normalize(alias)
    if not norm:
        return
    row = db.scalar(
        select(ProductAlias).where(ProductAlias.shop_id == shop_id, ProductAlias.alias == norm)
    )
    if row:
        row.product_id = product_id
    else:
        db.add(ProductAlias(shop_id=shop_id, alias=norm, product_id=product_id))
    db.flush()
