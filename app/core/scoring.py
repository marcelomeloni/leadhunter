"""Scores puros de priorização de leads e candidatos."""

import math

from app.core.parsing import to_float, to_int

HIGH_END_NAME_WORDS = (
    "boutique",
    "spa",
    "resort",
    "fazenda",
    "chalé",
    "vila",
    "villa",
    "refúgio",
)


def prelim_score(card: dict) -> float:
    """Potencial estimado só com dados do card: ``nota * log10(aval + 10)``."""
    nota = max(to_float(card.get("nota")), 0.0)
    aval = max(to_int(card.get("aval")), 0)
    return round(nota * math.log10(aval + 10), 4)


def has_phone(lead: dict) -> bool:
    """Indica se o lead tem telefone utilizável (campo normalizado ou bruto)."""
    return bool(
        str(lead.get("tel") or "").strip()
        or str(lead.get("tel_raw") or "").strip()
        or lead.get("contactavel") is True
    )


def lead_score(lead: dict) -> float:
    """Score comercial 0–100: nota, avaliações, contato, site, preço e perfil.

    Telefone e site são os maiores diferenciais de utilidade comercial, por
    isso recebem peso explícito (além do bônus de WhatsApp).
    """
    nota = to_float(lead.get("nota"))
    aval = max(to_int(lead.get("aval")), 0)
    score = 25.0 * (nota - 4.0)
    score += 20.0 * min(math.log10(aval + 1) / 3.5, 1.0)
    wpp_status = lead.get("wpp_status")
    if wpp_status == "confirmado_site":
        score += 15.0
    elif wpp_status == "provavel":
        score += 10.0
    else:
        score += 2.0
    phone = has_phone(lead)
    if phone:
        score += 10.0
    if lead.get("site"):
        score += 10.0
        if phone:
            score += 5.0
    nivel_preco = lead.get("nivel_preco") or 2
    score += 10.0 * min(float(nivel_preco) / 4.0, 1.0)
    nome = str(lead.get("nome") or "").casefold()
    if any(word in nome for word in HIGH_END_NAME_WORDS):
        score += 10.0
    if int(lead.get("grupo_unidades") or 1) > 3:
        score -= 15.0
    return round(max(0.0, min(100.0, score)), 1)


def score_badge(score: float) -> str:
    """Faixa visual de score (🔥 ≥ 75, ⭐ 55–74, • < 55)."""
    if score >= 75:
        return "🔥"
    if score >= 55:
        return "⭐"
    return "•"
