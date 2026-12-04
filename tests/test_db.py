import asyncio
import json
import queue
import sqlite3

from app.data.db import connect
from app.services import maps_scraper
from app.services.leads_store import LeadStore
from app.services.search_strategy import Cell


def _install_dummy_playwright(monkeypatch):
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

    import playwright.async_api as pw_async

    monkeypatch.setattr(pw_async, "async_playwright", lambda: _DummyPlaywright())
    monkeypatch.setattr(maps_scraper, "_launch_browser", fake_launch)
    monkeypatch.setattr(maps_scraper, "_open_context", fake_context)


def test_connect_creates_schema_and_is_idempotent(tmp_path):
    db_path = tmp_path / "leads.db"
    conn = connect(db_path)
    tables = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {
        "places_raw",
        "leads",
        "captures",
        "cell_runs",
        "outreach",
    } <= tables
    conn.close()

    again = connect(db_path)
    assert again.execute(
        "SELECT COUNT(*) AS n FROM sqlite_master WHERE name='leads'"
    ).fetchone()["n"] == 1
    again.close()


def test_lead_store_migrates_json_and_creates_backup(tmp_path):
    json_path = tmp_path / "leads.json"
    json_path.write_text(
        json.dumps(
            {
                "version": 1,
                "leads": {
                    "legacy-1": {
                        "nome": "Pousada Legada",
                        "tel": "(12) 98765-4321",
                        "status": "novo",
                    }
                },
                "captures": [
                    {"finished_at": "2026-01-01T00:00:00+00:00", "params": {}}
                ],
            }
        ),
        encoding="utf-8",
    )

    store = LeadStore(json_path)
    assert store.keys() == {"legacy-1"}
    assert not json_path.exists()
    assert (tmp_path / "leads.json.bak").exists()
    assert store.db_path.exists()

    with sqlite3.connect(store.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM captures").fetchone()[0] == 1


def test_places_raw_cache_and_refilter(tmp_path):
    store = LeadStore(tmp_path / "leads.json")
    cards = [
        {"place_id": "0x1:0x1", "nome": "A", "nota": 4.9, "aval": 500},
        {"place_id": "0x2:0x2", "nome": "B", "nota": 4.2, "aval": 800},
        {"place_id": "0x3:0x3", "nome": "C", "nota": 4.7, "aval": 10},
        {"url": "https://x/sem-id", "nome": "D", "nota": 4.8, "aval": 100},
    ]
    assert store.cache_cards(cards) == 4

    top = store.cached_cards(min_rating=4.5, min_reviews=100)
    assert {card["nome"] for card in top} == {"A", "D"}

    all_cards = store.cached_cards()
    assert len(all_cards) == 4
    assert all_cards[0]["nome"] == "A"


def test_lead_store_records_capture_and_transfers(tmp_path):
    store = LeadStore(tmp_path / "leads.json")
    store.upsert({"place_id": "0xa:0xb", "nome": "Hotel A", "nota": 4.8, "aval": 500})
    store.record_capture({"location": "X"}, {"stopped": False})

    assert store.stats()["novo"] == 1
    assert store.mark_all_novo_as_transferido() == 1
    assert store.stats()["transferido"] == 1

    reopened = LeadStore(tmp_path / "leads.json")
    assert reopened.stats()["transferido"] == 1


def test_raw_count_last_center_and_null_cards(tmp_path):
    store = LeadStore(tmp_path / "leads.json")
    store.cache_cards(
        [
            {"place_id": "0x1:0x1", "nome": "Sem Nota"},
            {"place_id": "0x2:0x2", "nome": "Com Nota", "nota": 4.4, "aval": 60},
        ]
    )
    assert store.raw_count() == 2
    assert len(store.cached_cards(0.0, 0)) == 2
    assert [c["nome"] for c in store.cached_cards(4.3, 50)] == ["Com Nota"]

    store.record_capture(
        {"location": "Campos do Jordão, SP"},
        {"center": {"lat": -22.7395, "lng": -45.5910}, "stopped": False},
    )
    assert store.last_center_for("campos do jordão, sp") == (-22.7395, -45.5910)
    assert store.last_center_for("Outra Cidade") is None
    store.close()


def test_refilter_from_cache_without_scraping(tmp_path, monkeypatch):
    store = LeadStore(tmp_path / "leads.json")
    store.upsert(
        {
            "place_id": "0x1:0x1",
            "nome": "Pousada Já Conhecida",
            "tel_raw": "(12) 98765-4321",
            "nota": 4.8,
            "aval": 120,
            "lat": -22.74,
            "lng": -45.59,
        }
    )
    store.cache_cards(
        [
            {
                "place_id": "0x1:0x1",
                "nome": "Pousada Já Conhecida",
                "nota": 4.9,
                "aval": 150,
                "lat": -22.74,
                "lng": -45.59,
                "url": "https://maps.google.com/?cid=1",
            },
            {
                "place_id": "0x2:0x2",
                "nome": "Pousada 4.4",
                "nota": 4.4,
                "aval": 80,
                "lat": -22.74,
                "lng": -45.59,
                "url": "https://maps.google.com/?cid=2",
            },
            {
                "place_id": "0x3:0x3",
                "nome": "Fora do Raio",
                "nota": 4.9,
                "aval": 300,
                "lat": -23.55,
                "lng": -46.63,
                "url": "https://maps.google.com/?cid=3",
            },
        ]
    )
    store.record_capture(
        {"location": "Campos do Jordão"},
        {"center": {"lat": -22.7395, "lng": -45.5910}, "stopped": False},
    )

    # 1) Com min_rating=4.5, só a já conhecida passa no SQL e pula detalhe sem abrir Playwright.
    events = queue.Queue()
    stop = asyncio.Event()
    stats = asyncio.run(
        maps_scraper.refilter_from_cache(
            {
                "location": "Campos do Jordão",
                "radius_km": 15,
                "min_rating": 4.5,
                "min_reviews": 30,
                "whatsapp_mode": "equilibrado",
            },
            events,
            stop,
            store=store,
        )
    )
    assert stats["from_cache"] is True
    assert stats["queries"] == []
    assert stats["detail_skipped"] == 1
    assert stats["discarded"]["fora_raio"] == 1
    assert store.get_by_place_id("0x1:0x1")["nota"] == 4.9

    # 2) Ao baixar min_rating para 4.3, a Pousada 4.4 aparece para detalhe sem rodar busca no Maps.
    _install_dummy_playwright(monkeypatch)

    async def fake_enrich(_context, card, _events, _stop):
        enriched = dict(card)
        enriched["tel_raw"] = "(12) 99123-4567"
        return enriched, False

    monkeypatch.setattr(maps_scraper, "_enrich", fake_enrich)

    stats2 = asyncio.run(
        maps_scraper.refilter_from_cache(
            {
                "location": "Campos do Jordão",
                "radius_km": 15,
                "min_rating": 4.3,
                "min_reviews": 30,
                "whatsapp_mode": "equilibrado",
            },
            queue.Queue(),
            asyncio.Event(),
            store=store,
        )
    )
    assert stats2["queries"] == []
    assert stats2["new"] == 1
    assert stats2["detail_skipped"] == 1
    assert store.get_by_place_id("0x2:0x2") is not None
    store.close()


def test_checkpoint_and_last_interrupted_capture(tmp_path):
    store = LeadStore(tmp_path / "leads.json")
    cid = store.start_capture({"location": "Campos", "types": ["pousada"]})
    store.record_cell_run(cid, "pousada", "k1", 40, 35, False, True, "")
    store.record_cell_run(cid, "pousada", "k2", 0, 0, False, False, "timeout")

    assert store.completed_cells(cid) == {("pousada", "k1")}
    runs = store.completed_cell_runs(cid)
    assert runs[("pousada", "k1")]["n_new"] == 35
    assert store.last_interrupted_capture()["id"] == cid

    # Refiltragem do cache não deve esconder a captação interrompida anterior.
    store.record_capture({"location": "Campos", "from_cache": True}, {"stopped": False})
    assert store.last_interrupted_capture()["id"] == cid

    # Se parada pelo usuário (stopped=True), ainda fica elegível para retomada.
    store.finish_capture(cid, {"stopped": True})
    assert store.last_interrupted_capture()["id"] == cid

    # Ao concluir sem stopped, deixa de aparecer como interrompida.
    store.finish_capture(cid, {"stopped": False})
    assert store.last_interrupted_capture() is None
    store.close()


def test_capture_resumes_skipping_completed_cells(tmp_path, monkeypatch):
    store = LeadStore(tmp_path / "leads.json")
    _install_dummy_playwright(monkeypatch)

    cell_a = Cell(-22.74, -45.59, 7.5, 0)
    cell_b = Cell(-22.80, -45.65, 7.5, 0)
    scraped_cells: list[str] = []

    async def fake_resolve(_ctx, _loc, _events, _stop):
        return (-22.74, -45.59)

    async def fake_enrich(_ctx, card, _events, _stop):
        enriched = dict(card)
        enriched["tel_raw"] = "(12) 98765-4321"
        return enriched, False

    monkeypatch.setattr(maps_scraper, "_resolve_center", fake_resolve)
    monkeypatch.setattr(maps_scraper, "_enrich", fake_enrich)
    monkeypatch.setattr(
        maps_scraper, "generate_cells", lambda _lat, _lng, _r: [cell_a, cell_b]
    )

    stop1 = asyncio.Event()
    events1 = queue.Queue()

    async def fake_scrape_run1(_page, query, _stop, _events, **_kwargs):
        scraped_cells.append(query.cell.key)
        return maps_scraper.CellResult(
            [
                {
                    "place_id": "0xa:0xa",
                    "nome": "Pousada A",
                    "url": "https://maps.google.com/?cid=a",
                    "nota": 4.8,
                    "aval": 100,
                    "lat": -22.74,
                    "lng": -45.59,
                }
            ],
            exhausted=True,
        )

    orig_put = events1.put

    def stop_after_first_cell(ev):
        orig_put(ev)
        if ev.kind == "stats" and (ev.payload or {}).get("cells", {}).get("executed") == 1:
            stop1.set()

    events1.put = stop_after_first_cell

    monkeypatch.setattr(maps_scraper, "_scrape_cell", fake_scrape_run1)
    params = {
        "location": "Campos",
        "types": ["pousada"],
        "keywords": [],
        "radius_km": 15.0,
        "min_rating": 4.5,
        "min_reviews": 30,
        "whatsapp_mode": "equilibrado",
        "query_delay": (0, 0),
    }
    stats1 = asyncio.run(
        maps_scraper.capture(params, events1, stop1, store=store)
    )
    assert stats1["stopped"] is True
    assert scraped_cells == [cell_a.key]
    interrupted = store.last_interrupted_capture()
    assert interrupted is not None

    scraped_cells.clear()

    async def fake_scrape_run2(_page, query, _stop, _events, **_kwargs):
        scraped_cells.append(query.cell.key)
        return maps_scraper.CellResult(
            [
                {
                    "place_id": "0xb:0xb",
                    "nome": "Pousada B",
                    "url": "https://maps.google.com/?cid=b",
                    "nota": 4.7,
                    "aval": 90,
                    "lat": -22.80,
                    "lng": -45.65,
                }
            ],
            exhausted=True,
        )

    monkeypatch.setattr(maps_scraper, "_scrape_cell", fake_scrape_run2)
    stats2 = asyncio.run(
        maps_scraper.capture(
            {**params, "resume_capture_id": interrupted["id"]},
            queue.Queue(),
            asyncio.Event(),
            store=store,
        )
    )
    assert scraped_cells == [cell_b.key]
    assert stats2["cells"]["resumed"] == 1
    assert stats2["stopped"] is False
    assert store.get_by_place_id("0xa:0xa") is not None
    assert store.get_by_place_id("0xb:0xb") is not None
    assert store.last_interrupted_capture() is None
    store.close()


def test_budget_and_14_day_cell_cache(tmp_path, monkeypatch):
    store = LeadStore(tmp_path / "leads.json")
    _install_dummy_playwright(monkeypatch)

    cell_a = Cell(-22.74, -45.59, 7.5, 0)
    cell_b = Cell(-22.80, -45.65, 7.5, 0)
    ran: list[str] = []

    async def fake_resolve(_ctx, _loc, _events, _stop):
        return (-22.74, -45.59)

    async def fake_enrich(_ctx, card, _events, _stop):
        enriched = dict(card)
        enriched["tel_raw"] = "(12) 98765-4321"
        return enriched, False

    async def fake_scrape(_page, query, _stop, _events, **_kwargs):
        ran.append(query.cell.key)
        return maps_scraper.CellResult(
            [
                {
                    "place_id": f"0x1:{query.cell.lat}",
                    "nome": "Pousada Teste",
                    "url": f"https://maps.google.com/?cid={query.cell.lat}",
                    "nota": 4.8,
                    "aval": 100,
                    "lat": query.cell.lat,
                    "lng": query.cell.lng,
                }
            ],
            exhausted=True,
        )

    monkeypatch.setattr(maps_scraper, "_resolve_center", fake_resolve)
    monkeypatch.setattr(maps_scraper, "_enrich", fake_enrich)
    monkeypatch.setattr(maps_scraper, "_scrape_cell", fake_scrape)
    monkeypatch.setattr(
        maps_scraper, "generate_cells", lambda _lat, _lng, _r: [cell_a, cell_b]
    )

    params = {
        "location": "Campos",
        "types": ["pousada"],
        "keywords": [],
        "radius_km": 15.0,
        "min_rating": 4.5,
        "min_reviews": 30,
        "whatsapp_mode": "equilibrado",
        "max_queries": 1,
        "query_delay": (0, 0),
    }
    stats1 = asyncio.run(
        maps_scraper.capture(params, queue.Queue(), asyncio.Event(), store=store)
    )
    assert stats1["budget_stopped"] is True
    assert len(ran) == 1

    # Segunda execução sem max_queries: a célula já concluída nos últimos 14 dias é pulada!
    ran.clear()
    stats2 = asyncio.run(
        maps_scraper.capture(
            {**params, "max_queries": None},
            queue.Queue(),
            asyncio.Event(),
            store=store,
        )
    )
    assert stats2["cells"]["cached_skipped"] == 1
    assert len(ran) == 1

    removed = store.reset_all()
    assert removed == 2
    assert store.leads() == []
    assert store.raw_count() == 0
    assert store.last_interrupted_capture() is None
    assert store.recent_completed_cells() == set()
    store.close()


def test_empty_cell_cache_roundtrip(tmp_path):
    store = LeadStore(tmp_path / "leads.json")
    key = "-22.7395,-45.5910,15.00"
    store.mark_empty_cell(None, key, "pousada")
    assert store.recent_empty_cells() == {key}
    store.mark_empty_cell(7, key, "hotel")
    assert store.recent_empty_cells() == {key}

    store.reset_all()
    assert store.recent_empty_cells() == set()
    store.close()
