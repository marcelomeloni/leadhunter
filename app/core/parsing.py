"""Parsers puros de texto do Google Maps (sem I/O, sem Playwright, sem UI)."""

import re
from urllib.parse import unquote

PLACE_ID_RE = re.compile(r"!1s(0x[0-9a-f]+:0x[0-9a-f]+)", re.IGNORECASE)
PLACE_ID_PAIR_RE = re.compile(r"(0x[0-9a-f]+:0x[0-9a-f]+)", re.IGNORECASE)

RATING_RE = re.compile(r"(\d[.,]\d)\s*(?:estrelas?|stars?)", re.IGNORECASE)
REVIEWS_RE = re.compile(
    r"([\d.,]+)\s*(mil|k)?\s*(?:avalia[çc][õo]es|coment[áa]rios|reviews?)",
    re.IGNORECASE,
)
PAREN_RE = re.compile(r"\(\s*([\d.,]+)\s*(mil|k)?\s*\)", re.IGNORECASE)
_FALLBACK_RATING_RE = re.compile(
    r"(?<![\d.,])([3-5][.,]\d)(?![\d.,])\b(?!\s*(?:mil|k)\b)", re.IGNORECASE
)


def to_float(value) -> float:
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def to_int(value) -> int:
    digits = re.sub(r"\D", "", str(value or ""))
    return int(digits) if digits else 0


def _parse_number(num: str, suffix: str | None) -> int:
    suffix = (suffix or "").lower()
    if suffix in ("mil", "k"):
        return int(round(to_float(num) * 1000))
    return to_int(num)


def parse_reviews_paren(text) -> int:
    """Extrai avaliações do formato ``4,9(2,3 mil)`` / ``4,7 (1.200)``."""
    match = PAREN_RE.search(str(text or ""))
    if not match:
        return 0
    return _parse_number(match.group(1), match.group(2))


def parse_reviews(text) -> int:
    text = str(text or "")
    match = REVIEWS_RE.search(text)
    if match:
        return _parse_number(match.group(1), match.group(2))
    return parse_reviews_paren(text)


def extract_place_id(href) -> str:
    """Extrai o identificador estável do lugar a partir do ``href``.

    Prefere o par completo ``0x...:0x...`` (``!1s`` ou em qualquer posição),
    aceitando também URLs percent-encoded. Mantém fallbacks antigos para
    links sem o par, evitando perder cards que antes eram aproveitados.
    """
    text = unquote(str(href or "")).strip()
    if not text:
        return ""
    match = PLACE_ID_RE.search(text)
    if match:
        return match.group(1)
    match = PLACE_ID_PAIR_RE.search(text)
    if match:
        return match.group(1)
    match = re.search(r"!1s([^!?&]+)", text)
    if match:
        return match.group(1).strip()
    match = re.search(r"place_id:([^&]+)", text)
    if match:
        return match.group(1).strip()
    match = re.search(r"/place/([^/@?]+)", text)
    if match:
        return match.group(1).strip()
    return text


def parse_rating_reviews(text) -> tuple[float, int]:
    """Retorna ``(nota, avaliações)`` a partir do texto de um card/detalhe.

    Aceita formatos como ``"4,9(2,3 mil)"``, ``"4.5 (87)"``,
    ``"3,2k reviews"`` e ``"4,7 estrelas 1,2 mil avaliações"``.
    """
    text = str(text or "")
    nota = 0.0
    match = RATING_RE.search(text)
    if match:
        nota = to_float(match.group(1))
    aval = parse_reviews(text)
    if not nota:
        match = _FALLBACK_RATING_RE.search(text)
        if match:
            nota = to_float(match.group(1))
    return float(nota), int(aval)
