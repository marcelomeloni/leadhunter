from app.core.scoring import lead_score, prelim_score, score_badge


def test_prelim_score_grows_with_rating_and_reviews():
    low = prelim_score({"nota": 4.0, "aval": 10})
    high_reviews = prelim_score({"nota": 4.0, "aval": 1000})
    high_rating = prelim_score({"nota": 4.9, "aval": 10})
    assert high_reviews > low
    assert high_rating > low


def test_prelim_score_handles_missing_or_invalid_data():
    assert prelim_score({}) == 0.0
    assert prelim_score({"nota": None, "aval": "abc"}) == 0.0
    assert prelim_score({"nota": "4,7", "aval": "1.200"}) > 0


def test_prelim_score_exact_formula():
    assert prelim_score({"nota": 4.0, "aval": 90}) == 8.0


def test_lead_score_and_badges():
    top = lead_score(
        {
            "nome": "Hotel Boutique Serra",
            "nota": 4.9,
            "aval": 1200,
            "wpp_status": "confirmado_site",
            "site": "https://hotel.com.br",
            "nivel_preco": 4,
        }
    )
    mid = lead_score(
        {
            "nome": "Pousada Simples",
            "nota": 4.5,
            "aval": 100,
            "wpp_status": "provavel",
        }
    )
    chain = lead_score(
        {
            "nome": "Rede Hotel",
            "nota": 4.5,
            "aval": 100,
            "wpp_status": "incerto",
            "grupo_unidades": 5,
        }
    )
    assert 75 <= top <= 100
    assert top > mid > chain
    assert score_badge(top) == "🔥"
    assert score_badge(60.0) == "⭐"
    assert score_badge(40.0) == "•"


def test_lead_score_prioritizes_phone_and_site():
    base = {"nota": 4.5, "aval": 100, "wpp_status": "incerto"}
    sem_contato = lead_score(base)
    com_telefone = lead_score({**base, "tel": "+5512999999999"})
    com_site = lead_score({**base, "site": "https://pousada.com.br"})
    telefone_e_site = lead_score(
        {**base, "tel": "+5512999999999", "site": "https://pousada.com.br"}
    )
    assert com_telefone > sem_contato
    assert com_site > sem_contato
    assert telefone_e_site > com_telefone
    assert telefone_e_site > com_site
