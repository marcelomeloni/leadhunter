"""Planejamento determinístico das buscas no Google Maps.

O plano é a base da prévia na interface e da execução no scraper. Ordem:
tipos isolados, palavras-chave isoladas e combinações gramaticais por tipo.
"""

from dataclasses import dataclass
from urllib.parse import quote

TEMPLATES: dict[str, list[str]] = {
    "pousada": ["pousada {k}", "pousada com {k}", "pousada boutique"],
    "hotel": ["hotel {k}", "hotel com {k}", "hotel boutique", "hotel fazenda"],
}

BUDGET_MODES: dict[str, int | None] = {
    "rapido": 40,
    "padrao": 120,
    "completo": None,
}
DEFAULT_BUDGET_MODE = "padrao"

SYNONYMS_HIGH_END: list[str] = [
    "chalé",
    "resort",
    "hotel boutique",
    "hotel fazenda",
    "spa hotel",
    "lodge",
    "refúgio",
]

PRESETS: dict[str, dict] = {
    "Alto padrão": {
        "types": [
            "pousada",
            "hotel",
            "chalé",
            "resort",
            "hotel fazenda",
            "hotel boutique",
        ],
        "keywords": ["boutique", "luxo", "vista", "piscina", "spa"],
        "min_rating": 4.6,
        "min_reviews": 50,
    },
    "Pousadas": {
        "types": ["pousada", "pousada boutique", "chalé"],
        "keywords": ["romântica", "vista", "piscina"],
        "min_rating": 4.5,
        "min_reviews": 30,
    },
    "Hotéis fazenda": {
        "types": ["hotel fazenda", "resort", "lodge"],
        "keywords": ["lazer", "natureza", "família"],
        "min_rating": 4.4,
        "min_reviews": 30,
    },
}

_MASCULINE_TYPES = {
    "hotel",
    "resort",
    "chalé",
    "lodge",
    "refúgio",
    "bangalô",
    "spa hotel",
    "hotel boutique",
    "hotel fazenda",
}

_FEATURE_NOUNS = {
    "vista",
    "piscina",
    "piscina aquecida",
    "hidro",
    "hidromassagem",
    "spa",
    "lareira",
    "varanda",
    "sacada",
    "ofurô",
    "cachoeira",
    "lago",
    "café",
    "café da manhã",
    "lazer",
    "natureza",
}

_FEM_TO_MASC = {
    "romântica": "romântico",
    "charmosa": "charmoso",
    "exclusiva": "exclusivo",
    "luxuosa": "luxuoso",
    "privativa": "privativo",
    "completa": "completo",
    "aconchegante": "aconchegante",
}


@dataclass(frozen=True)
class Query:
    term: str
    url: str

    def as_dict(self) -> dict:
        return {"term": self.term, "url": self.url}


def normalize(text) -> str:
    return " ".join(str(text or "").strip().split())


def dedupe_terms(values) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        term = normalize(value)
        key = term.casefold()
        if term and key not in seen:
            seen.add(key)
            out.append(term)
    return out


def search_url(term: str, location: str) -> str:
    text = " ".join(part for part in (normalize(term), normalize(location)) if part)
    return "https://www.google.com/maps/search/" + quote(text, safe="") + "?hl=pt-BR"


def combine_type_keyword(type_term: str, keyword: str) -> str:
    """Combina tipo e palavra-chave respeitando preposição e gênero."""
    t_norm = normalize(type_term)
    k_norm = normalize(keyword)
    t_cf = t_norm.casefold()
    k_cf = k_norm.casefold()
    if k_cf in _FEATURE_NOUNS:
        return f"{t_norm} com {k_norm}"
    if t_cf in _MASCULINE_TYPES and k_cf in _FEM_TO_MASC:
        return f"{t_norm} {_FEM_TO_MASC[k_cf]}"
    return f"{t_norm} {k_norm}"


def build_terms(keywords, types) -> list[str]:
    """Gera tipos isolados e combinações gramaticais (keywords só entram sozinhas se não houver tipos)."""
    type_terms = dedupe_terms(types)
    keyword_terms = dedupe_terms(keywords)
    if not type_terms:
        return keyword_terms

    terms: list[str] = list(type_terms)
    for type_term in type_terms:
        type_cf = type_term.casefold()
        for keyword in keyword_terms:
            if type_cf == keyword.casefold():
                continue
            terms.append(combine_type_keyword(type_term, keyword))
        if keyword_terms and type_cf in TEMPLATES:
            for template in TEMPLATES[type_cf]:
                if "{k}" not in template:
                    terms.append(template)

    return dedupe_terms(terms)


def plan_phases(keywords, types) -> tuple[list[str], list[str]]:
    """Separa termos em Fase 1 (descoberta por tipo) e Fase 2 (aprofundamento).

    Quando não há tipos selecionados, promove as palavras-chave para a Fase 1
    para que a busca não comece vazia.
    """
    phase1 = dedupe_terms(types)
    if not phase1:
        return dedupe_terms(keywords), []
    p1_keys = {term.casefold() for term in phase1}
    phase2 = [
        term
        for term in build_terms(keywords, types)
        if term.casefold() not in p1_keys
    ]
    return phase1, phase2


def build_query_plan(keywords, types, location: str) -> list[Query]:
    """Gera o plano de termos e as URLs por localização textual."""
    return [
        Query(term=term, url=search_url(term, location))
        for term in build_terms(keywords, types)
    ]
