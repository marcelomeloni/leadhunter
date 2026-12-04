"""Detecção de links de WhatsApp em HTML (lógica pura, sem rede)."""

import re

WA_NUMBER_RE = re.compile(
    r"(?:wa\.me/|api\.whatsapp\.com/send/?\?(?:[^\"'\s>]*&)?phone=|"
    r"web\.whatsapp\.com/send\?(?:[^\"'\s>]*&)?phone=|whatsapp://send\?phone=)"
    r"\+?(\d{10,15})",
    re.IGNORECASE,
)
WA_SHORTLINK_RE = re.compile(r"wa\.me/message/[A-Z0-9]+", re.IGNORECASE)

WHATSAPP_MODES = ("estrito", "equilibrado", "permissivo")
DEFAULT_WHATSAPP_MODE = "equilibrado"


def normalize_whatsapp_number(raw) -> str | None:
    digits = re.sub(r"\D", "", str(raw or ""))
    if not digits:
        return None
    if digits.startswith("55") and len(digits) in (12, 13):
        return "+" + digits
    if len(digits) in (10, 11):
        return "+55" + digits
    if 10 <= len(digits) <= 15:
        return "+" + digits
    return None


def _unescape_html_urls(html) -> str:
    text = str(html or "")
    if "\\/" in text:
        text = text.replace("\\/", "/")
    if "%2B" in text or "%2b" in text:
        text = text.replace("%2B", "+").replace("%2b", "+")
    return text


def find_whatsapp_numbers(html) -> list[str]:
    """Retorna números achados em links ``wa.me``/``api.whatsapp.com``."""
    found = set()
    cleaned = _unescape_html_urls(html)
    for match in WA_NUMBER_RE.findall(cleaned):
        number = normalize_whatsapp_number(match)
        if number:
            found.add(number)
    return sorted(found)


def has_whatsapp_shortlink(html) -> bool:
    return bool(WA_SHORTLINK_RE.search(_unescape_html_urls(html)))


def site_probe_from_html(html) -> dict:
    return {
        "numbers": find_whatsapp_numbers(html),
        "shortlink": has_whatsapp_shortlink(html),
    }
