import json

from app.services.leads_store import LeadStore


def _write_leads(path, leads):
    path.write_text(
        json.dumps({"version": 1, "leads": leads, "captures": []}),
        encoding="utf-8",
    )


def test_migration_classifies_existing_leads(tmp_path):
    path = tmp_path / "leads.json"
    _write_leads(
        path,
        {
            "old-mobile": {
                "nome": "Pousada Móvel",
                "tel": "(12) 8765-4321",
                "status": "novo",
            },
            "old-service": {
                "nome": "Rede 0800",
                "tel": "0800 123 4567",
                "status": "novo",
            },
            "old-landline": {
                "nome": "Hotel Fixo",
                "tel": "+55 (12) 3663-1234",
                "status": "novo",
            },
        },
    )

    store = LeadStore(path)
    by_hash = {lead["nome"]: lead for lead in store.leads()}

    mobile = by_hash["Pousada Móvel"]
    assert mobile["tel"] == "+5512987654321"
    assert mobile["tel_tipo"] == "mobile"
    assert mobile["tel_corrigido"] is True
    assert mobile["wpp_status"] == "provavel"
    assert mobile["wpp_fonte"] == "telefone_movel"
    assert mobile["contactavel"] is True

    service = by_hash["Rede 0800"]
    assert service["tel"] == ""
    assert service["tel_tipo"] == "service"
    assert service["wpp_status"] == "ausente"
    assert service["contactavel"] is False

    landline = by_hash["Hotel Fixo"]
    assert landline["tel"] == "+551236631234"
    assert landline["tel_tipo"] == "landline"
    assert landline["wpp_status"] == "incerto"
    assert landline["wpp_fonte"] == "telefone_fixo"

    assert set(store.keys()) == {"old-mobile", "old-service", "old-landline"}
    assert store.migrate_phones() == 0


def test_get_by_place_id_and_touch_card(tmp_path):
    store = LeadStore(tmp_path / "leads.json")
    store.upsert(
        {
            "place_id": "0x1:0x2",
            "nome": "Hotel Teste",
            "tel_raw": "(12) 98765-4321",
            "nota": 4.5,
            "aval": 100,
        }
    )

    lead = store.get_by_place_id("0x1:0x2")
    assert lead is not None
    assert lead["last_detail_at"]

    assert store.touch_card("0x1:0x2", {"nota": 4.8, "aval": 250}) is True
    updated = store.get_by_place_id("0x1:0x2")
    assert updated["nota"] == 4.8
    assert updated["aval"] == 250
    assert updated["tel"] == "+5512987654321"
    assert updated["wpp_status"] == "provavel"

    assert store.get_by_place_id("0x9:0x9") is None
    assert store.touch_card("0x9:0x9", {"nota": 4.0}) is False


def test_upsert_fills_phone_fields(tmp_path):
    store = LeadStore(tmp_path / "leads.json")
    outcome, key = store.upsert(
        {
            "place_id": "0x1:0x2",
            "nome": "Hotel Teste",
            "tel_raw": "(12) 3663-1234",
        }
    )
    assert outcome == "new"
    lead = {lead["hash"]: lead for lead in store.leads()}[key]
    assert lead["tel"] == "+551236631234"
    assert lead["tel_tipo"] == "landline"
    assert lead["wpp_status"] == "incerto"
    assert lead["contactavel"] is True


def test_recent_capture_types_reads_last_five_captures(tmp_path):
    store = LeadStore(tmp_path / "leads.db")
    for idx in range(7):
        store.record_capture(
            {"location": "Limeira", "types": [f"tipo{idx}", "pousada"]},
            {"found": 0, "stopped": False},
        )
    recent = store.recent_capture_types(limit=5)
    assert "tipo6" in recent
    assert "tipo2" in recent
    assert "tipo0" not in recent
    assert "tipo1" not in recent
    assert recent.count("pousada") == 1
