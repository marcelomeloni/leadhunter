from datetime import datetime, timedelta, timezone

from app.core.freshness import needs_detail, parse_iso

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def _lead(days_ago=5, **overrides):
    stamp = (NOW - timedelta(days=days_ago)).isoformat()
    lead = {
        "tel": "+5512987654321",
        "wpp_status": "provavel",
        "last_detail_at": stamp,
        "last_seen": stamp,
    }
    lead.update(overrides)
    return lead


def test_unknown_place_needs_detail():
    assert needs_detail(None, now=NOW) is True


def test_fresh_lead_with_contact_skips_detail():
    assert needs_detail(_lead(5), now=NOW) is False


def test_old_lead_needs_detail():
    assert needs_detail(_lead(31), now=NOW) is True


def test_missing_contact_needs_detail():
    assert needs_detail(_lead(5, tel=""), now=NOW) is True
    assert needs_detail(_lead(5, wpp_status=""), now=NOW) is True


def test_missing_or_invalid_timestamp_needs_detail():
    assert needs_detail(_lead(5, last_detail_at="", last_seen=""), now=NOW) is True
    lead = _lead(5, last_detail_at="ontem", last_seen="ontem")
    assert needs_detail(lead, now=NOW) is True


def test_falls_back_to_last_seen():
    lead = _lead(5, last_detail_at="")
    assert needs_detail(lead, now=NOW) is False


def test_parse_iso_handles_z_and_naive():
    assert parse_iso("2026-12-03T12:00:00Z") == NOW
    parsed = parse_iso("2026-12-03T12:00:00")
    assert parsed is not None and parsed.tzinfo is not None
    assert parse_iso("") is None
    assert parse_iso(None) is None
