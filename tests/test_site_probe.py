import asyncio
import queue

from app.core.site_probe import (
    extract_emails,
    extract_instagram,
    merge_probe,
    probe_from_html,
)
from app.services import site_probe_worker
from app.services.leads_store import LeadStore


def test_extract_instagram_ignores_reserved_and_duplicates():
    html = """
    <a href="https://www.instagram.com/pousada_serra/?hl=pt">Instagram</a>
    <a href="https://instagram.com/pousada_serra">Repetido</a>
    <a href="https://instagram.com/p/Cabc123">Post</a>
    <a href="https://instagram.com/reel/Cabc123">Reel</a>
    """
    assert extract_instagram(html) == ["pousada_serra"]


def test_extract_emails_skips_images_and_duplicates():
    html = "Contato: Reservas@Pousada.com.br e logo@2x.png e reservas@pousada.com.br."
    assert extract_emails(html) == ["reservas@pousada.com.br"]


def test_probe_and_merge_from_html():
    html = (
        'WhatsApp <a href="https://wa.me/5512999999999">fale</a> '
        'Instagram <a href="https://instagram.com/pousada_serra">ig</a> '
        "email contato@pousada.com.br"
    )
    probe = probe_from_html(html)
    assert probe["numbers"] == ["+5512999999999"]
    assert probe["instagram"] == ["pousada_serra"]
    assert probe["emails"] == ["contato@pousada.com.br"]

    merged = merge_probe(
        {"numbers": ["+5512888888888"], "shortlink": False},
        probe,
    )
    assert merged["numbers"] == ["+5512888888888", "+5512999999999"]
    assert merged["instagram"] == ["pousada_serra"]
    assert merged["emails"] == ["contato@pousada.com.br"]


def test_site_probe_worker_enriches_existing_lead(tmp_path, monkeypatch):
    store = LeadStore(tmp_path / "leads.json")
    store.upsert(
        {
            "place_id": "0x1:0x1",
            "nome": "Pousada Serra",
            "nota": 4.8,
            "aval": 100,
            "site": "https://pousadaserra.com.br",
        }
    )

    async def fake_contacts(_site, **_kwargs):
        return {
            "numbers": ["+5512999999999"],
            "shortlink": False,
            "instagram": ["pousada_serra"],
            "emails": ["contato@pousadaserra.com.br"],
        }

    monkeypatch.setattr(site_probe_worker, "find_site_contacts", fake_contacts)
    state = asyncio.run(
        site_probe_worker.enrich_existing_sites(
            store,
            queue.Queue(),
            asyncio.Event(),
            pause=(0, 0),
        )
    )
    assert state["probed"] == 1
    assert state["whatsapp"] == 1
    assert state["instagram"] == 1
    assert state["email"] == 1

    lead = store.get_by_place_id("0x1:0x1")
    assert lead["wpp_status"] == "confirmado_site"
    assert lead["wpp_numero"] == "+5512999999999"
    assert lead["instagram"] == "pousada_serra"
    assert lead["email"] == "contato@pousadaserra.com.br"
    assert lead["contactavel"] is True
    assert store.leads_needing_site_probe() == []
    store.close()
