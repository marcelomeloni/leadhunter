from app.core.parsing import (
    extract_place_id,
    parse_rating_reviews,
    parse_reviews_paren,
)


def test_rating_reviews_table():
    cases = [
        ("4,9(2,3 mil)", (4.9, 2300)),
        ("4,7 (1.200)", (4.7, 1200)),
        ("4.5 (87)", (4.5, 87)),
        ("3,2k reviews", (0.0, 3200)),
        ("4,7 estrelas 1,2 mil avaliações", (4.7, 1200)),
        ("Sem avaliações", (0.0, 0)),
    ]
    for text, expected in cases:
        assert parse_rating_reviews(text) == expected


def test_parse_reviews_paren_only_matches_parentheses():
    assert parse_reviews_paren("4,9(2,3 mil)") == 2300
    assert parse_reviews_paren("4,7 (1.200)") == 1200
    assert parse_reviews_paren("4.5 (87)") == 87
    assert parse_reviews_paren("sem parênteses") == 0
    assert parse_reviews_paren(None) == 0


def test_rating_reviews_handles_none_and_empty():
    assert parse_rating_reviews(None) == (0.0, 0)
    assert parse_rating_reviews("") == (0.0, 0)


def test_thousands_without_suffix():
    assert parse_rating_reviews("4.6 estrelas 1.234 avaliações") == (4.6, 1234)


BASE_URL = (
    "https://www.google.com/maps/place/Pousada+Vale/data=!4m6!3m5"
    "!1s0x94cc0a123:0xabc456!8m2!3d-22.7395!4d-45.5910"
)


def test_extract_place_id_keeps_full_pair():
    assert extract_place_id(BASE_URL) == "0x94cc0a123:0xabc456"


def test_extract_place_id_accepts_percent_encoded_pair():
    url = BASE_URL.replace(":0xabc456", "%3A0xabc456")
    assert extract_place_id(url) == "0x94cc0a123:0xabc456"


def test_extract_place_id_distinguishes_pairs_sharing_prefix():
    a = extract_place_id("https://x/maps/place/A/data=!1s0x94cc0a:0xabc")
    b = extract_place_id("https://x/maps/place/B/data=!1s0x94cc0a:0xdef")
    assert a == "0x94cc0a:0xabc"
    assert b == "0x94cc0a:0xdef"
    assert a != b


def test_extract_place_id_fallbacks():
    assert extract_place_id("https://x/maps/place/A?place_id:0xabc123") == "0xabc123"
    assert extract_place_id("https://x/maps/place/Pousada+Vale/@-22.7,-45.5,17z") == (
        "Pousada+Vale"
    )
    assert extract_place_id("https://x/...!1s0x94cc0a!8m2...") == "0x94cc0a"
    assert extract_place_id(None) == ""
