"""Sonda de links de WhatsApp no site do lead (HTTP simples, sem Playwright)."""

import asyncio
import urllib.request

from app.core.whatsapp import site_probe_from_html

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


async def find_whatsapp_on_site(
    site: str, timeout: float = 8.0, max_pages: int = 4
) -> dict:
    """Procura links ``wa.me``/``api.whatsapp.com`` na home e páginas de contato.

    Faz no máximo ``max_pages`` requisições, para assim que encontra um número.
    Retorna ``{"numbers": [...], "shortlink": bool}``.
    """
    base = _normalize_site(site)
    if not base:
        return {"numbers": [], "shortlink": False}

    found: set[str] = set()
    shortlink = False
    for path in CONTACT_PATHS[: max(1, max_pages)]:
        html = await asyncio.to_thread(_fetch_html, base + path, timeout)
        if not html:
            continue
        probe = site_probe_from_html(html)
        found.update(probe["numbers"])
        shortlink = shortlink or probe["shortlink"]
        if found:
            break
    return {"numbers": sorted(found), "shortlink": shortlink}
