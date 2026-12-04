import asyncio
import queue

from app.services import maps_scraper
from app.services.leads_store import LeadStore
from app.services.search_plan import (
    PRESETS,
    SYNONYMS_HIGH_END,
    build_terms,
    combine_type_keyword,
    plan_phases,
)
from app.services.search_strategy import Cell


def test_plan_phases_splits_types_and_combined_terms():
    phase1, phase2 = plan_phases(["romântica", "vista"], ["Pousada", "Hotel"])
    assert phase1 == ["Pousada", "Hotel"]
    assert phase2 == [
        "Pousada romântica",
        "Pousada com vista",
        "pousada boutique",
        "Hotel romântico",
        "Hotel com vista",
        "hotel boutique",
        "hotel fazenda",
    ]
    assert phase1 + phase2 == build_terms(["romântica", "vista"], ["Pousada", "Hotel"])


def test_combine_type_keyword_grammar_and_high_end_preset():
    assert combine_type_keyword("hotel", "vista") == "hotel com vista"
    assert combine_type_keyword("hotel", "romântica") == "hotel romântico"
    assert combine_type_keyword("pousada", "piscina") == "pousada com piscina"
    assert combine_type_keyword("pousada", "romântica") == "pousada romântica"

    high_end = PRESETS["Alto padrão"]
    for core in ("pousada", "hotel", "chalé", "resort", "hotel fazenda", "hotel boutique"):
        assert core in high_end["types"]
    assert "lodge" not in high_end["types"]
    assert high_end["min_rating"] >= 4.5


def test_plan_phases_falls_back_to_keywords_when_no_types():
    phase1, phase2 = plan_phases(["chalé", "resort"], [])
    assert phase1 == ["chalé", "resort"]
    assert phase2 == []


def test_two_phase_capture_runs_phase2_only_on_saturated_cells(tmp_path, monkeypatch):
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

    cell_cold = Cell(-22.74, -45.59, 7.5, 4)
    cell_hot = Cell(-22.80, -45.65, 7.5, 4)
    ran: list[tuple[str, str]] = []

    async def fake_scrape(_page, query, _stop, _events, **_kwargs):
        ran.append((query.term, query.cell.key))
        if query.cell.key == cell_hot.key and query.term == "pousada":
            return maps_scraper.CellResult(
                [
                    {
                        "place_id": "0x1:0x1",
                        "nome": "Pousada Hot",
                        "url": "https://maps.google.com/?cid=1",
                        "nota": 4.8,
                        "aval": 100,
                        "lat": -22.80,
                        "lng": -45.65,
                    }
                ],
                exhausted=False,
                capped=True,
            )
        return maps_scraper.CellResult([], exhausted=True, capped=False)

    import playwright.async_api as pw_async

    monkeypatch.setattr(pw_async, "async_playwright", lambda: _DummyPlaywright())
    monkeypatch.setattr(maps_scraper, "_launch_browser", fake_launch)
    monkeypatch.setattr(maps_scraper, "_open_context", fake_context)
    monkeypatch.setattr(maps_scraper, "_resolve_center", fake_resolve)
    monkeypatch.setattr(maps_scraper, "_scrape_cell", fake_scrape)
    monkeypatch.setattr(maps_scraper, "_enrich", fake_enrich)
    monkeypatch.setattr(
        maps_scraper,
        "generate_cells",
        lambda _lat, _lng, _r: [cell_cold, cell_hot],
    )

    asyncio.run(
        maps_scraper.capture(
            {
                "location": "Campos",
                "types": ["pousada"],
                "keywords": ["vista"],
                "radius_km": 15.0,
                "min_rating": 4.5,
                "min_reviews": 30,
                "whatsapp_mode": "equilibrado",
                "query_delay": (0, 0),
            },
            queue.Queue(),
            asyncio.Event(),
            store=store,
        )
    )
    store.close()

    # Fase 1 rodou nas duas células; Fase 2 (só combinados, nunca keyword solta) só na célula saturada.
    assert ("pousada", cell_cold.key) in ran
    assert ("pousada", cell_hot.key) in ran
    assert ("vista", cell_hot.key) not in ran
    assert ("pousada com vista", cell_hot.key) in ran
    assert ("pousada boutique", cell_hot.key) in ran
    assert ("pousada com vista", cell_cold.key) not in ran
