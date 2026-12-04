"""Decisão pura de quando vale reabrir o detalhe de um lugar já conhecido."""

from datetime import datetime, timezone

DEFAULT_MAX_AGE_DAYS = 30


def parse_iso(value) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def needs_detail(
    lead: dict | None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    now: datetime | None = None,
) -> bool:
    """``True`` se o detalhe precisa ser aberto de novo.

    Pula (retorna ``False``) apenas quando o lead já tem telefone e
    ``wpp_status`` e o último detalhe é recente. Sem data confiável,
    reabre por segurança.
    """
    if not lead:
        return True
    if not lead.get("tel") or not lead.get("wpp_status"):
        return True
    stamp = lead.get("last_detail_at") or lead.get("last_seen")
    parsed = parse_iso(stamp)
    if parsed is None:
        return True
    now = now or datetime.now(timezone.utc)
    age = now - parsed
    return age.total_seconds() > max_age_days * 86400
