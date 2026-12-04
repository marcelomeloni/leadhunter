"""Catálogo de pacotes e renderização de modelos de mensagem (lógica pura)."""

from __future__ import annotations

PACKAGES = {
    "Reels Express": "R$ 450 – R$ 600",
    "Imersão Pousada": "R$ 850 – R$ 1.200",
    "Combo Master": "R$ 1.500 – R$ 2.200",
}

DEFAULT_TEMPLATE = (
    "Olá, equipe da {nome}! Tudo bem?\n\n"
    "Vi o trabalho de vocês em {cidade} e achei o espaço incrível. "
    "Faço conteúdo em 4K com drone (Reels e vídeos institucionais) que ajuda a "
    "aumentar reservas diretas.\n\n"
    "Tenho o pacote {pacote} ({preco}) que combina bem com a proposta de vocês. "
    "Posso enviar alguns exemplos?"
)


def package_price(pacote: str | None) -> str:
    return PACKAGES.get(str(pacote or ""), "")


def render_message(corpo: str, card: dict, pacote: str | None = None,
                   preco: str | None = None) -> str:
    """Substitui as variáveis conhecidas mantendo o restante do texto intacto."""
    card = card or {}
    pkg = pacote or card.get("pacote") or ""
    price = preco or package_price(pkg) or card.get("preco") or ""
    values = {
        "nome": card.get("nome") or "",
        "cidade": card.get("cidade") or "",
        "pacote": pkg,
        "preco": price,
        "instagram": card.get("instagram") or "",
        "nota": card.get("nota") or "",
    }
    text = str(corpo or "")
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text
