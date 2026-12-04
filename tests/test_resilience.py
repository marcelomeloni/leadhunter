import asyncio
import queue
import random

from app.core.resilience import (
    AdaptiveConcurrency,
    Backoff,
    CircuitBreaker,
    classify_block_content,
)
from app.services import maps_scraper
from app.services.leads_store import LeadStore
from app.services.search_strategy import Cell


def test_classify_block_content():
    assert classify_block_content("https://www.google.com/sorry/index", "") == "captcha_ou_consent"
    assert classify_block_content("https://consent.google.com/m", "") == "captcha_ou_consent"
    assert (
        classify_block_content(
            "https://www.google.com/maps",
            "Nossos sistemas detectaram tráfego incomum.",
        )
        == "captcha"
    )
    assert (
        classify_block_content(
            "https://www.google.com/maps",
            "Unusual traffic from your computer network.",
        )
        == "captcha"
    )
    assert classify_block_content("https://www.google.com/maps", "Pousada Sol") is None


def test_backoff_exponential_and_reset():
    backoff = Backoff(base=10, cap=30, rng=random.Random(0))
    d1 = backoff.failure()
    d2 = backoff.failure()
    d3 = backoff.failure()
    assert 8.0 <= d1 <= 12.0
    assert 16.0 <= d2 <= 24.0
    assert 24.0 <= d3 <= 36.0
    backoff.success()
    assert backoff.fails == 0


def test_circuit_breaker_and_adaptive_concurrency():
    breaker = CircuitBreaker(max_blocks=3)
    assert breaker.record_block() is False
    assert breaker.record_block() is False
    breaker.record_success()
    assert breaker.consecutive_blocks == 0
    assert breaker.record_block() is False
    assert breaker.record_block() is False
    assert breaker.record_block() is True

    conc = AdaptiveConcurrency(initial=2, min_workers=1, max_workers=3, streak_to_grow=3)
    assert conc.current == 2
    assert conc.record_success() == 2
    assert conc.record_success() == 2
    assert conc.record_success() == 3
    assert conc.record_failure() == 2
    assert conc.on_block() == 1


def test_capture_handles_single_block_and_circuit_breaker(tmp_path, monkeypatch):
    store = LeadStore(tmp_path / "leads.json")

    class _DummyPage:
        async def close(self):
            pass

    class _DummyContext:
        async def new_page(self):
            return _DummyPage()

        async def close(self):
            pass

    class _DummyBrowser:
        async def close(self):
            pass

    class _DummyPlaywright:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    async def fake_launch(_pw):
        return _DummyBrowser()

    async def fake_context(_browser):
        return _DummyContext()

    async def fake_resolve(_ctx, _loc, _events, _stop):
        return (-22.74, -45.59)

    async def fake_enrich(_ctx, card, _events, _stop):
        return card, False

    import playwright.async_api as pw_async

    monkeypatch.setattr(pw_async, "async_playwright", lambda: _DummyPlaywright())
    monkeypatch.setattr(maps_scraper, "_launch_browser", fake_launch)
    monkeypatch.setattr(maps_scraper, "_open_context", fake_context)
    monkeypatch.setattr(maps_scraper, "_resolve_center", fake_resolve)
    monkeypatch.setattr(maps_scraper, "_enrich", fake_enrich)
    monkeypatch.setattr(
        maps_scraper, "generate_cells", lambda _lat, _lng, _r: [Cell(-22.74, -45.59, 7.5, 0)]
    )

    # Caso 1: 1 bloqueio reinsere a célula e recupera na segunda tentativa
    attempts = 0

    async def scrape_recover(_page, _query, _stop, _events, **_kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return maps_scraper.CellResult([], exhausted=True, error="bloqueio: captcha", blocked="captcha")
        return maps_scraper.CellResult([], exhausted=True)

    monkeypatch.setattr(maps_scraper, "_scrape_cell", scrape_recover)
    params = {
        "location": "Campos",
        "types": ["pousada"],
        "keywords": [],
        "radius_km": 10.0,
        "min_rating": 4.5,
        "min_reviews": 30,
        "whatsapp_mode": "equilibrado",
        "query_delay": (0, 0),
        "backoff_base": 0.01,
        "ignore_cell_cache": True,
    }
    stats1 = asyncio.run(
        maps_scraper.capture(params, queue.Queue(), asyncio.Event(), store=store)
    )
    assert attempts == 2
    assert stats1["blocked_stopped"] is False

    # Caso 2: 3 bloqueios seguidos abrem o disjuntor
    async def scrape_always_blocked(_page, _query, _stop, _events, **_kwargs):
        return maps_scraper.CellResult([], exhausted=True, error="bloqueio: captcha", blocked="captcha")

    monkeypatch.setattr(maps_scraper, "_scrape_cell", scrape_always_blocked)
    stats2 = asyncio.run(
        maps_scraper.capture(params, queue.Queue(), asyncio.Event(), store=store)
    )
    assert stats2["blocked_stopped"] is True
    store.close()
