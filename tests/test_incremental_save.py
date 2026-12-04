import asyncio
import queue

from app.services import maps_scraper
from app.services.leads_store import LeadStore


def _card(place_id: str, nome: str) -> dict:
    return {
        "place_id": place_id,
        "nome": nome,
        "url": f"https://maps.google.com/?cid={place_id}",
        "nota": 4.8,
        "aval": 100,
        "lat": -22.80,
        "lng": -45.65,
    }


def test_enrich_saves_each_lead_before_batch_finishes(tmp_path, monkeypatch):
    store = LeadStore(tmp_path / "leads.json")
    gate = asyncio.Event()
    second_started = asyncio.Event()

    async def fake_enrich(_context, card, _events, _stop):
        if card["place_id"] == "b":
            second_started.set()
            await gate.wait()
        item = dict(card)
        item["tel_raw"] = "(12) 98765-4321"
        item["categoria"] = "Pousada"
        return item, False

    monkeypatch.setattr(maps_scraper, "_enrich", fake_enrich)
    events: queue.Queue = queue.Queue()
    stop = asyncio.Event()
    discarded = maps_scraper._init_discarded()
    counters = {"new": 0, "dup": 0, "detail_failed": 0}

    def emit_stats() -> None:
        return None

    cards = [_card("a", "Pousada A"), _card("b", "Pousada B")]

    async def run() -> None:
        task = asyncio.create_task(
            maps_scraper._enrich_and_save(
                None,
                cards,
                store,
                0.0,
                0,
                "permissivo",
                events,
                stop,
                discarded,
                counters,
                emit_stats,
                progress_base=0.0,
                target_city="",
            )
        )
        await asyncio.wait_for(second_started.wait(), timeout=2)
        for _ in range(200):
            if any(lead.get("place_id") == "a" for lead in store.leads()):
                break
            await asyncio.sleep(0.01)

        saved_before = {lead.get("place_id") for lead in store.leads()}
        assert "a" in saved_before
        assert "b" not in saved_before

        gate.set()
        await asyncio.wait_for(task, timeout=2)

    try:
        asyncio.run(run())
        assert {lead.get("place_id") for lead in store.leads()} == {"a", "b"}
        assert counters["new"] == 2
    finally:
        store.close()
