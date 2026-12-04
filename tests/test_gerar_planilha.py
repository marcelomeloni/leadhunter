import csv
import pytest

from app.services import gerar_planilha
from app.services.gerar_planilha import SEM_CIDADE_LABEL, filter_leads_by_cities, summarize_cities


SAMPLE_LEADS = [
    {
        "nome": "Pousada Araucária",
        "cidade": "Campos do Jordão",
        "wpp_numero": "+5512999990001",
        "categoria": "Pousada",
        "score": 88.0,
        "nota": 4.9,
        "aval": 120,
    },
    {
        "nome": "Hotel Serra Verde",
        "cidade": "Monte Verde",
        "tel": "+5535999990002",
        "categoria": "Hotel",
        "score": 74.0,
        "nota": 4.6,
        "aval": 85,
    },
    {
        "nome": "Chalé Sem Cidade",
        "cidade": "",
        "tel": "+5511999990003",
        "categoria": "Chalé",
        "score": 60.0,
    },
]


def test_gerar_includes_cidade_column(tmp_path, monkeypatch):
    monkeypatch.setattr(gerar_planilha, "OUTPUT_DIR", tmp_path)
    out = gerar_planilha.gerar(SAMPLE_LEADS)
    assert out.exists()

    with open(out, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    assert len(rows) == 3
    assert "Cidade" in rows[0]
    assert rows[0]["Cidade"] == "Campos do Jordão"
    assert rows[1]["Cidade"] == "Monte Verde"
    assert rows[2]["Cidade"] == ""


def test_gerar_filters_by_selected_city_and_uses_slug(tmp_path, monkeypatch):
    monkeypatch.setattr(gerar_planilha, "OUTPUT_DIR", tmp_path)
    out = gerar_planilha.gerar(SAMPLE_LEADS, cidades=["campos do jordão"])
    assert "campos_do_jordao" in out.name

    with open(out, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    assert len(rows) == 1
    assert rows[0]["Nome da Organização"] == "Pousada Araucária"
    assert rows[0]["Cidade"] == "Campos do Jordão"


def test_filter_and_summarize_cities():
    summary = summarize_cities(SAMPLE_LEADS)
    assert summary == [
        ("Campos do Jordão", 1),
        ("Monte Verde", 1),
        (SEM_CIDADE_LABEL, 1),
    ]

    only_empty = filter_leads_by_cities(SAMPLE_LEADS, [SEM_CIDADE_LABEL])
    assert [l["nome"] for l in only_empty] == ["Chalé Sem Cidade"]

    multi = filter_leads_by_cities(SAMPLE_LEADS, ["Campos do Jordão", "Monte Verde"])
    assert len(multi) == 2


def test_gerar_custom_output_path_and_empty_error(tmp_path):
    custom = tmp_path / "sub" / "meu_export.csv"
    out = gerar_planilha.gerar(SAMPLE_LEADS, cidades=["Monte Verde"], output_path=custom)
    assert out == custom
    assert custom.exists()

    with pytest.raises(ValueError):
        gerar_planilha.gerar(SAMPLE_LEADS, cidades=["Cidade Inexistente"])


def test_extract_cidade_handles_brazilian_address_variants():
    from app.services.maps_scraper import _extract_cidade

    assert (
        _extract_cidade("Av. Macedo Soares, 123 - Capivari, Campos do Jordão - SP, 12460-000")
        == "Campos do Jordão"
    )
    assert (
        _extract_cidade("Rua A, 10 - Centro - Monte Verde - MG, 37653-000")
        == "Monte Verde"
    )
    assert _extract_cidade("Centro - Tiradentes - MG") == "Tiradentes"
    assert _extract_cidade("Gramado, RS") == "Gramado"
    assert _extract_cidade("") == ""
