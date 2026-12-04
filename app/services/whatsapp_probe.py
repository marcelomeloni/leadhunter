"""Sonda de links de WhatsApp no site do lead (HTTP simples, sem Playwright)."""

import asyncio
import urllib.request

from app.core.site_probe import merge_probe, probe_from_html

CONTACT_PATHS = ("", "/contato", "/contact", "/fale-conosco", "/reservas")
MAX_BYTES = 400_000
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


def _normalize_site(site: str) -> str | None:
    text = str(site or "").strip()
    if not text:
        return None
    if not text.startswith(("http://", "https://")):
        text = "https://" + text
    return text.rstrip("/")


def _fetch_html(url: str, timeout: float) -> str | None:
    try:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml",
            },
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if getattr(response, "status", 200) != 200:
                return None
            content_type = response.headers.get_content_type()
            if content_type not in ("text/html", "application/xhtml+xml"):
                return None
            data = response.read(MAX_BYTES)
            charset = response.headers.get_content_charset() or "utf-8"
            return data.decode(charset, errors="replace")
    except Exception:
        return None


async def find_site_contacts(
    site: str, timeout: float = 8.0, max_pages: int = 4
) -> dict:
    """Procura WhatsApp, Instagram e e-mails na home e páginas de contato.

    Faz no máximo ``max_pages`` requisições e para quando encontra os três
    tipos de contato. Retorna chaves ``numbers``, ``shortlink``,
    ``instagram`` e ``emails``.
    """
    base = _normalize_site(site)
    merged = {
        "numbers": [],
        "shortlink": False,
        "instagram": [],
        "emails": [],
    }
    if not base:
        return merged

    for path in CONTACT_PATHS[: max(1, max_pages)]:
        html = await asyncio.to_thread(_fetch_html, base + path, timeout)
        if not html:
            continue
        merge_probe(merged, probe_from_html(html))
        if (
            merged["numbers"]
            and merged["instagram"]
            and merged["emails"]
        ):
            break
    merged["numbers"] = sorted(set(merged["numbers"]))
    return merged


async def find_whatsapp_on_site(
    site: str, timeout: float = 8.0, max_pages: int = 4
) -> dict:
    """Compatibilidade: retorna apenas os campos de WhatsApp da sonda."""
    contacts = await find_site_contacts(site, timeout=timeout, max_pages=max_pages)
    return {
        "numbers": contacts.get("numbers") or [],
        "shortlink": bool(contacts.get("shortlink")),
    }
