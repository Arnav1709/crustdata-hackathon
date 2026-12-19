from app.matching import match_product, normalize, save_alias


def test_normalize_strips_pack_words_and_punctuation():
    assert normalize("Paracetamol 500mg") == "paracetamol 500"
    assert normalize("ORS Sachets (Orange)") == "ors orange"
    assert normalize("Cetirizine-10 TAB") == "cetirizine 10"
    assert normalize("Dolo-650 strip of 15") == "dolo 650 of 15"


def test_normalize_devanagari_is_latin_and_deterministic():
    assert normalize("पैरासिटामोल") == normalize("पैरासिटामोल")
    assert normalize("पैरासिटामोल").isascii()
    assert normalize("ओआरएस") == "oares"
    assert normalize("पैरासिटामोल 500") == "pairasitamol 500"


def test_match_exact_after_normalising(db, shop, make_product):
    product = make_product(name="Paracetamol 500mg")
    make_product(name="Paracetamol 650mg")
    m = match_product(db, shop.id, "paracetamol 500")
    assert (m.product.id, m.method, m.score) == (product.id, "exact", 100)


def test_match_alias(db, shop, make_product):
    product = make_product(name="Paracetamol 500mg")
    save_alias(db, shop.id, "PCM", product.id)
    db.commit()
    m = match_product(db, shop.id, "pcm")
    assert (m.product.id, m.method) == (product.id, "alias")


def test_devanagari_alias(db, shop, make_product):
    product = make_product(name="ORS sachets")
    save_alias(db, shop.id, "ओआरएस", product.id)
    assert match_product(db, shop.id, "ओआरएस").product.id == product.id


def test_match_fuzzy_above_threshold(db, shop, make_product):
    product = make_product(name="Cetirizine 10mg")
    make_product(name="ORS sachets")
    m = match_product(db, shop.id, "cetrizine 10")
    assert m.method == "fuzzy" and m.product.id == product.id and m.score >= 88


def test_fuzzy_never_merges_different_strengths(db, shop, make_product):
    p500 = make_product(name="Paracetamol 500mg")
    m = match_product(db, shop.id, "Paracetamol 650")
    assert m.product is None and m.method == "none" and m.candidates[0][0].id == p500.id
    p650 = make_product(name="Paracetamol 650mg")
    assert match_product(db, shop.id, "paracetamol 650 tab").product.id == p650.id


def test_unknown_stays_unmatched_with_candidates(db, shop, make_product):
    make_product(name="Paracetamol 500mg")
    make_product(name="ORS sachets")
    m = match_product(db, shop.id, "vicks vaporub")
    assert m.product is None and m.method == "none"
    assert len(m.candidates) == 2


def test_other_shops_products_never_match(db, shop, make_product):
    from app.models import Shop

    other = Shop(name="Other")
    db.add(other)
    db.commit()
    make_product(name="Paracetamol 500mg", shop_id=other.id)
    assert match_product(db, shop.id, "paracetamol 500").product is None


def test_save_alias_repoints_existing(db, shop, make_product):
    a, b = make_product(name="A one"), make_product(name="B two")
    save_alias(db, shop.id, "x", a.id)
    save_alias(db, shop.id, "x", b.id)
    assert match_product(db, shop.id, "x").product.id == b.id
