import asyncio
import queue

from app.services import maps_scraper
from app.services.leads_store import LeadStore
from app.services.search_strategy import Cell


def test_empty_cell_is_skipped_and_cached(tmp_path, monkeypatch):
    store = LeadStore(tmp_path / "leads.json")
    cell = Cell(-22.74, -45.59, 7.5, 0)
    ran: list[str] = []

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

    async def fake_scrape(_page, query, _stop, _events, **_kwargs):
        ran.append(query.term)
        return maps_scraper.CellResult([], exhausted=True, capped=False)

    import playwright.async_api as pw_async

    monkeypatch.setattr(pw_async, "async_playwright", lambda: _DummyPlaywright())
    monkeypatch.setattr(maps_scraper, "_launch_browser", fake_launch)
    monkeypatch.setattr(maps_scraper, "_open_context", fake_context)
    monkeypatch.setattr(maps_scraper, "_resolve_center", fake_resolve)
    monkeypatch.setattr(maps_scraper, "_scrape_cell", fake_scrape)
    monkeypatch.setattr(
        maps_scraper, "generate_cells", lambda _lat, _lng, _r: [cell]
    )

    stats = asyncio.run(
        maps_scraper.capture(
            {
                "location": "Campos",
                "types": ["pousada", "hotel"],
                "keywords": [],
                "radius_km": 15.0,
                "min_rating": 0,
                "min_reviews": 0,
                "whatsapp_mode": "equilibrado",
                "max_queries": None,
                "query_delay": (0, 0),
                "long_pause_range": (0, 0),
                "term_stop_window": 1,
                "site_probe": False,
            },
            queue.Queue(),
            asyncio.Event(),
            store=store,
        )
    )

    assert sorted(ran) == ["hotel", "pousada"]
    assert stats["cells"]["empty_cells"] == 1
    assert stats["cells"]["term_stops"] == 2
    assert stats["empty_cells"] == 1
    assert stats["term_stops"] == 2
    assert stats["site_probe"]["pending"] == 0
    assert stats["new_per_search"] == 0.0
    cached = store.recent_empty_cells()
    assert len(cached) == 1
    assert cell.key == (-22.74, -45.59, 7.5)
    assert next(iter(cached)) == "-22.7400,-45.5900,7.50"
    store.close()
