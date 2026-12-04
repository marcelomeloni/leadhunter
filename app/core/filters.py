"""Filtros puros do funil (nota, avaliações, raio e política de WhatsApp)."""

import re
import unicodedata

from app.core.phone import classify_br_phone
from app.core.whatsapp import (
    DEFAULT_WHATSAPP_MODE,
    WHATSAPP_MODES,
    normalize_whatsapp_number,
)
from app.services.search_strategy import haversine_km

CATEGORY_INCLUDE = {
    "pousada",
    "hotel",
    "resort",
    "hotel fazenda",
    "hotel boutique",
    "chalé",
    "spa",
    "lodge",
    "cabana",
    "refúgio",
    "bangalô",
}

CATEGORY_EXCLUDE = {
    "motel",
    "restaurante",
    "bar",
    "mirante",
    "agência de viagens",
    "loja",
    "padaria",
    "cafeteria",
    "parque",
    "igreja",
}

_EXCLUDE_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(word) for word in sorted(CATEGORY_EXCLUDE)) + r")\b",
    re.I,
)


def category_ok(cat: str | None) -> bool:
    """Descarta categorias claramente fora de hospedagem; mantém vazio."""
    if not cat or not str(cat).strip():
        return True
    return not bool(_EXCLUDE_RE.search(str(cat)))


LODGING_RE = re.compile(
    r"pousada|hotel|chal[eé]|resort|hospedagem|hospedaria|lodge|cabana|fazenda|"
    r"spa|ref[uú]gio|bangal[oô]|flat|apart|airbnb|albergue|alojamento|hostel|"
    r"camping|ch[aá]cara|rancho|s[ií]tio|villa|est[aâ]ncia|su[ií]tes?|"
    r"casa de (?:f[eé]rias|campo|temporada)|aluguel de temporada",
    re.I,
)


def _norm_city(text: str | None) -> str:
    cleaned = " ".join(str(text or "").strip().split()).casefold()
    if not cleaned:
        return ""
    decomposed = unicodedata.normalize("NFKD", cleaned)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def extract_target_city(location: str | None) -> str:
    """Extrai o nome da cidade alvo a partir do campo de localização."""
    text = " ".join(str(location or "").strip().split())
    if not text:
        return ""
    head = re.split(r"[,/]", text, maxsplit=1)[0].strip()
    head = re.sub(r"\s*-\s*[A-Za-z]{2}$", "", head).strip()
    return head


def city_matches(
    item_city: str | None, item_address: str | None, target_city: str | None
) -> bool:
    """Confere se o local pertence à cidade alvo (ignora quando sem endereço)."""
    target = _norm_city(target_city)
    if not target:
        return True
    city = _norm_city(item_city)
    if city:
        return city == target
    addr = _norm_city(item_address)
    if addr:
        return bool(re.search(rf"\b{re.escape(target)}\b", addr))
    return True


def lodging_relevance(cards: list[dict]) -> float:
    """Fração dos cards cujo nome ou categoria indica hospedagem."""
    if not cards:
        return 0.0
    ok = sum(
        1
        for card in cards
        if LODGING_RE.search(str(card.get("nome") or card.get("name") or ""))
        or LODGING_RE.search(str(card.get("categoria") or ""))
    )
    return ok / len(cards)


def _to_float(value) -> float:
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def _to_int(value) -> int:
    digits = re.sub(r"\D", "", str(value or ""))
    return int(digits) if digits else 0


def rating_discard_reason(
    item: dict, min_rating: float, min_reviews: int
) -> str | None:
    """Retorna o motivo de descarte por nota/avaliações ou ``None``."""
    nota = _to_float(item.get("nota"))
    aval = _to_int(item.get("aval"))
    if nota <= 0:
        return "nota_ausente"
    if aval <= 0:
        return "avaliacoes_ausentes"
    if nota < min_rating:
        return "nota_baixa"
    if aval < min_reviews:
        return "avaliacoes_baixas"
    return None


def prefilter_cards(
    cards: list[dict],
    min_rating: float,
    min_reviews: int,
    center: tuple[float, float] | None = None,
    radius_km: float | None = None,
) -> tuple[list[dict], list[dict], dict[str, int], int]:
    """Aplica filtro de raio e pré-filtro de nota/avaliações nos cards.

    Retorna ``(inside_radius, candidates, discarded_counts, no_coords)``.
    """
    discarded: dict[str, int] = {
        "fora_raio": 0,
        "categoria_excluida": 0,
        "nota_ausente": 0,
        "avaliacoes_ausentes": 0,
        "nota_baixa": 0,
        "avaliacoes_baixas": 0,
    }
    no_coords = 0
    if center is not None and radius_km is not None and radius_km > 0:
        inside: list[dict] = []
        for card in cards:
            lat, lng = card.get("lat"), card.get("lng")
            if lat is None or lng is None:
                no_coords += 1
                inside.append(card)
                continue
            distance = haversine_km(center[0], center[1], float(lat), float(lng))
            if distance > radius_km:
                discarded["fora_raio"] += 1
                continue
            inside.append(card)
    else:
        inside = list(cards)

    candidates: list[dict] = []
    for card in inside:
        if not category_ok(card.get("categoria")):
            discarded["categoria_excluida"] += 1
            continue
        nota = _to_float(card.get("nota"))
        aval = _to_int(card.get("aval"))
        if nota > 0 and aval > 0:
            reason = rating_discard_reason(card, min_rating, min_reviews)
            if reason:
                discarded[reason] += 1
                continue
        candidates.append(card)

    return inside, candidates, discarded, no_coords


def _raw_phone(lead: dict) -> str:
    return str(
        lead.get("tel_raw") or lead.get("tel") or lead.get("phone") or ""
    ).strip()


def apply_whatsapp_policy(
    lead: dict, mode: str | None, site_probe: dict | None
) -> str | None:
    """Aplica a política de WhatsApp; retorna o motivo de descarte ou ``None``.

    Modos: ``estrito`` (só móvel ou wa.me no site), ``equilibrado`` (fixo só
    se o site tiver wa.me) e ``permissivo`` (qualquer telefone). Muta ``lead``
    preenchendo os campos ``tel_*``/``wpp_*``.
    """
    mode = mode if mode in WHATSAPP_MODES else DEFAULT_WHATSAPP_MODE
    raw = _raw_phone(lead)
    info = classify_br_phone(raw)
    lead["tel"] = info.e164 or ""
    lead["tel_tipo"] = info.kind
    lead["tel_corrigido"] = info.corrected
    lead["contactavel"] = bool(info.e164)

    numbers = []
    for raw_number in (site_probe or {}).get("numbers", []):
        number = normalize_whatsapp_number(raw_number)
        if number:
            numbers.append(number)
    if numbers:
        lead["wpp_numero"] = numbers[0]
        lead["wpp_status"] = "confirmado_site"
        lead["wpp_fonte"] = "site"
        lead["wpp_numeros_site"] = numbers
        lead["contactavel"] = True
        return None

    if info.kind == "mobile":
        lead["wpp_numero"] = info.e164
        lead["wpp_status"] = "provavel"
        lead["wpp_fonte"] = "telefone_movel"
        return None

    if info.kind in ("invalid", "service"):
        lead["wpp_numero"] = ""
        lead["wpp_status"] = "ausente"
        lead["wpp_fonte"] = ""
        lead["contactavel"] = False
        if not re.sub(r"\D", "", raw):
            return "sem_telefone"
        return "telefone_invalido"

    lead["wpp_numero"] = info.e164
    lead["wpp_status"] = "incerto"
    lead["wpp_fonte"] = "telefone_fixo"
    if mode == "permissivo":
        return None
    return "fixo_sem_whatsapp"
