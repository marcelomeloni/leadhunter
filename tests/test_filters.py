from app.core.filters import (
    apply_whatsapp_policy,
    category_ok,
    city_matches,
    extract_target_city,
    lodging_relevance,
    prefilter_cards,
    rating_discard_reason,
)
from app.core.whatsapp import (
    find_whatsapp_numbers,
    has_whatsapp_shortlink,
    normalize_whatsapp_number,
)


def test_find_whatsapp_numbers_from_common_links():
    html = """
    <a href="https://wa.me/5512987654321">WhatsApp</a>
    <a href="https://api.whatsapp.com/send?phone=5511987654321">Fale conosco</a>
    <a href="https://wa.me/5512987654321">Duplicado</a>
    """
    assert find_whatsapp_numbers(html) == [
        "+5511987654321",
        "+5512987654321",
    ]


def test_find_whatsapp_numbers_accepts_domestic_number():
    assert find_whatsapp_numbers('href="https://wa.me/12987654321"') == [
        "+5512987654321"
    ]


def test_find_whatsapp_numbers_ignores_short_or_unrelated_links():
    html = '<a href="https://example.com/contato">Contato</a> wa.me/123'
    assert find_whatsapp_numbers(html) == []
    assert find_whatsapp_numbers(None) == []


def test_shortlink_detection():
    assert has_whatsapp_shortlink("https://wa.me/message/ABC123") is True
    assert has_whatsapp_shortlink("https://wa.me/5512987654321") is False


def test_normalize_whatsapp_number():
    assert normalize_whatsapp_number("5512987654321") == "+5512987654321"
    assert normalize_whatsapp_number("12987654321") == "+5512987654321"
    assert normalize_whatsapp_number("123") is None
    assert normalize_whatsapp_number(None) is None


def test_policy_confirms_whatsapp_from_site():
    lead = {"tel": "(12) 3663-1234"}
    reason = apply_whatsapp_policy(
        lead, "estrito", {"numbers": ["5512987654321"], "shortlink": False}
    )
    assert reason is None
    assert lead["wpp_status"] == "confirmado_site"
    assert lead["wpp_numero"] == "+5512987654321"
    assert lead["wpp_fonte"] == "site"
    assert lead["contactavel"] is True


def test_policy_keeps_mobile_without_site():
    lead = {"tel": "(12) 98765-4321"}
    assert apply_whatsapp_policy(lead, "estrito", None) is None
    assert lead["wpp_status"] == "provavel"
    assert lead["wpp_numero"] == "+5512987654321"


def test_policy_landline_modes():
    for mode, expected in (
        ("estrito", "fixo_sem_whatsapp"),
        ("equilibrado", "fixo_sem_whatsapp"),
        ("permissivo", None),
    ):
        lead = {"tel": "(12) 3663-1234"}
        assert apply_whatsapp_policy(lead, mode, None) == expected
        assert lead["wpp_status"] == "incerto"


def test_policy_without_phone_and_invalid():
    lead = {"tel": ""}
    assert apply_whatsapp_policy(lead, "equilibrado", None) == "sem_telefone"
    assert lead["wpp_status"] == "ausente"

    lead = {"tel": "(20) 98765-4321"}
    assert apply_whatsapp_policy(lead, "equilibrado", None) == "telefone_invalido"
    assert lead["contactavel"] is False

    lead = {"tel": "0800 123 4567"}
    assert apply_whatsapp_policy(lead, "equilibrado", None) == "telefone_invalido"
    assert lead["wpp_status"] == "ausente"


def test_prefilter_cards_applies_radius_and_rating():
    center = (-22.7395, -45.5910)
    cards = [
        {"nome": "Dentro Bom", "lat": -22.74, "lng": -45.59, "nota": 4.8, "aval": 120},
        {"nome": "Nota Baixa", "lat": -22.74, "lng": -45.59, "nota": 4.2, "aval": 200},
        {"nome": "Poucas Aval", "lat": -22.74, "lng": -45.59, "nota": 4.9, "aval": 5},
        {"nome": "Fora Raio", "lat": -23.5, "lng": -46.6, "nota": 4.9, "aval": 500},
        {"nome": "Sem Coords", "lat": None, "lng": None, "nota": 4.7, "aval": 80},
        {"nome": "Sem Nota Card", "lat": -22.74, "lng": -45.59, "nota": 0, "aval": 0},
    ]
    inside, candidates, discarded, no_coords = prefilter_cards(
        cards, min_rating=4.5, min_reviews=30, center=center, radius_km=10
    )
    assert len(inside) == 5
    assert no_coords == 1
    assert discarded["fora_raio"] == 1
    assert discarded["nota_baixa"] == 1
    assert discarded["avaliacoes_baixas"] == 1
    assert [c["nome"] for c in candidates] == [
        "Dentro Bom",
        "Sem Coords",
        "Sem Nota Card",
    ]
    assert rating_discard_reason({"nota": 0, "aval": 10}, 4.5, 5) == "nota_ausente"
    assert rating_discard_reason({"nota": 4.6, "aval": 0}, 4.5, 5) == "avaliacoes_ausentes"


def test_category_ok_and_prefilter_excludes_noise():
    assert category_ok(None) is True
    assert category_ok("Pousada") is True
    assert category_ok("Hotel boutique") is True
    assert category_ok("Pousada Bárbara") is True
    assert category_ok("Restaurante") is False
    assert category_ok("Bar e Lounge") is False
    assert category_ok("Mirante") is False

    cards = [
        {"nome": "Restaurante Vista", "categoria": "Restaurante", "nota": 4.9, "aval": 500},
        {"nome": "Pousada Boa", "categoria": "Pousada", "nota": 4.8, "aval": 120},
    ]
    _, candidates, discarded, _ = prefilter_cards(cards, 4.5, 30)
    assert discarded["categoria_excluida"] == 1
    assert [c["nome"] for c in candidates] == ["Pousada Boa"]


def test_lodging_relevance_detects_noisy_searches():
    noisy = [
        {"nome": "Clínica Spa Vida"},
        {"nome": "Restaurante Vista"},
        {"nome": "Loja Piscina"},
        {"nome": "Parque Municipal"},
        {"nome": "Pousada Sol"},
    ]
    assert lodging_relevance(noisy) == 0.4  # "Spa" + "Pousada"
    pure_noise = [
        {"nome": "Restaurante A"},
        {"nome": "Bar B"},
        {"nome": "Loja C"},
        {"nome": "Pousada D"},
    ]
    assert lodging_relevance(pure_noise) == 0.25
    assert lodging_relevance([]) == 0.0


def test_lodging_includes_hostel_camping_airbnb_and_escaped_whatsapp():
    assert category_ok("Hostel") is True
    assert category_ok("Cabana de camping") is True
    assert lodging_relevance([
        {"nome": "Airbnb Limeira"},
        {"nome": "Albergue Central"},
        {"nome": "Chácara Paraíso"},
        {"nome": "Alojamento Executivo"},
    ]) == 1.0
    escaped_html = r'{"url":"https:\/\/wa.me\/5519999998888"}'
    assert find_whatsapp_numbers(escaped_html) == ["+5519999998888"]


def test_city_filter_extracts_and_matches_target_city():
    assert extract_target_city("Limeira, SP") == "Limeira"
    assert extract_target_city("Campos do Jordão - SP") == "Campos do Jordão"
    assert city_matches("Limeira", "Rua A, 10, Limeira - SP", "Limeira") is True
    assert city_matches("Americana", "Rua B, 20, Americana - SP", "Limeira") is False
    assert city_matches("", "Av. C, 30, Limeira - SP", "Limeira") is True
    assert city_matches("", "Av. C, 30, Piracicaba - SP", "Limeira") is False
    assert lodging_relevance([{"nome": "Rancho do Lago"}, {"nome": "Casa de Temporada Sol"}]) == 1.0
