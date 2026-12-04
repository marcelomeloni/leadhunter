"""Extração pura de contatos (WhatsApp, Instagram e e-mail) do HTML de um site."""

from __future__ import annotations

import re

from app.core.whatsapp import site_probe_from_html

_INSTAGRAM_RE = re.compile(
    r"instagram\.com/([A-Za-z0-9_.]{2,40})", re.IGNORECASE
)
_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", re.IGNORECASE
)
# Caminhos do Instagram que não são perfis de estabelecimentos.
_IG_RESERVED = {
    "p",
    "reel",
    "reels",
    "explore",
    "accounts",
    "stories",
    "share",
    "tv",
    "about",
    "legal",
    "developer",
    "developers",
    "directory",
    "challenge",
}
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico")


def extract_instagram(html) -> list[str]:
    """Retorna perfis do Instagram encontrados no HTML (sem duplicatas)."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _INSTAGRAM_RE.findall(str(html or "")):
        handle = match.strip("/.").casefold()
        handle = handle.split("?", 1)[0].split("#", 1)[0].strip("/.")
        if not handle or handle in _IG_RESERVED or handle in seen:
            continue
        seen.add(handle)
        found.append(handle)
    return found


def extract_emails(html) -> list[str]:
    """Retorna e-mails válidos encontrados no HTML (sem duplicatas)."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _EMAIL_RE.findall(str(html or "")):
        email = match.strip().casefold().rstrip(".")
        if email.endswith(_IMAGE_SUFFIXES) or email in seen:
            continue
        seen.add(email)
        found.append(email)
    return found


def probe_from_html(html) -> dict:
    """Agrega WhatsApp, Instagram e e-mails de uma página."""
    return {
        **site_probe_from_html(html),
        "instagram": extract_instagram(html),
        "emails": extract_emails(html),
    }


def merge_probe(target: dict, incoming: dict) -> dict:
    """Mescla resultados de várias páginas preservando a ordem de descoberta."""
    numbers = list(dict.fromkeys([*(target.get("numbers") or []), *(incoming.get("numbers") or [])]))
    instagram = list(
        dict.fromkeys([*(target.get("instagram") or []), *(incoming.get("instagram") or [])])
    )
    emails = list(
        dict.fromkeys([*(target.get("emails") or []), *(incoming.get("emails") or [])])
    )
    target["numbers"] = numbers
    target["instagram"] = instagram
    target["emails"] = emails
    target["shortlink"] = bool(
        target.get("shortlink") or incoming.get("shortlink")
    )
    return target
