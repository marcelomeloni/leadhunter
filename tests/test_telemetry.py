import asyncio
import json
import queue

from app.services import maps_scraper
from app.services.leads_store import LeadStore
from app.services.search_strategy import Cell
from app.services.telemetry import TelemetryWriter


def test_telemetry_writer_records_jsonl_events(tmp_path):
    log_path = tmp_path / "telemetry" / "captacao-test.jsonl"
    writer = TelemetryWriter(log_path)
    writer.record_cell("pousada", "-22.7395,-45.5910,15.00", 40, 38, False, True, 1200)
    writer.record_yield(0.95)
    writer.record_detail("0x1:0x2", True, ["site"], 450)
    writer.close()

    lines = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(lines) == 3
    assert lines[0] == {
        "t": "cell",
        "term": "pousada",
        "cell": "-22.7395,-45.5910,15.00",
        "cards": 40,
        "new": 38,
        "exhausted": False,
        "capped": True,
        "ms": 1200,
        "blocked": None,
    }
    assert lines[1] == {"t": "yield", "window_new_ratio": 0.95}
    assert lines[2] == {
        "t": "detail",
        "place_id": "0x1:0x2",
        "ok": True,
        "missing": ["site"],
        "ms": 450,
    }


def test_telemetry_disabled_and_io_error_are_safe(tmp_path):
    disabled_path = tmp_path / "disabled.jsonl"
    writer = TelemetryWriter(disabled_path, enabled=False)
    writer.record_yield(0.5)
    writer.close()
    assert not disabled_path.exists()

    bad_path = tmp_path / "is_dir"
    bad_path.mkdir()
    failing = TelemetryWriter(bad_path)
    failing.record_yield(0.5)
    failing.close()


def test_capture_writes_telemetry_inside_store_dir(tmp_path, monkeypatch):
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

    async def fake_scrape(_page, _query, _stop, _events, **_kwargs):
        return maps_scraper.CellResult(
            [
                {
                    "place_id": "0x1:0x1",
                    "nome": "Pousada Sol",
                    "url": "https://maps.google.com/?cid=1",
                    "nota": 4.8,
                    "aval": 120,
                    "lat": -22.74,
                    "lng": -45.59,
                }
            ],
            exhausted=True,
        )

    async def fake_enrich(_ctx, card, _events, _stop):
        enriched = dict(card)
        enriched["tel_raw"] = "(12) 98765-4321"
        return enriched, False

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
        lambda _lat, _lng, _r: [Cell(-22.74, -45.59, 7.5, 0)],
    )

    asyncio.run(
        maps_scraper.capture(
            {
                "location": "Campos",
                "types": ["pousada"],
                "keywords": [],
                "radius_km": 10.0,
                "min_rating": 4.5,
                "min_reviews": 30,
                "whatsapp_mode": "equilibrado",
            },
            queue.Queue(),
            asyncio.Event(),
            store=store,
        )
    )
    store.close()

    files = list((tmp_path / "telemetry").glob("captacao-*.jsonl"))
    assert len(files) == 1
    events = [
        json.loads(line)
        for line in files[0].read_text(encoding="utf-8").splitlines()
    ]
    types = [ev["t"] for ev in events]
    assert types == ["cell", "yield", "detail"]
    assert events[2]["missing"] == ["site", "endereco"]
