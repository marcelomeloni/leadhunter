from app.services.search_strategy import parse_place_coords


def test_parse_place_coords_prefers_place_marker():
    url = (
        "https://www.google.com/maps/place/Pousada/data=!4m6!3m5"
        "!1s0x94cc0a:0xabc!8m2!3d-22.7395!4d-45.5910?hl=pt-BR"
    )
    assert parse_place_coords(url) == (-22.7395, -45.5910)


def test_parse_place_coords_url_center_fallback():
    url = "https://www.google.com/maps/search/pousada/@-22.7,-45.5,15z?hl=pt-BR"
    assert parse_place_coords(url) == (-22.7, -45.5)


def test_parse_place_coords_without_coords():
    assert parse_place_coords("https://www.google.com/maps/place/Pousada") == (
        None,
        None,
    )
    assert parse_place_coords(None) == (None, None)
    assert parse_place_coords("") == (None, None)
