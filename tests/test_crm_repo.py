from pathlib import Path

from app.data.crm_repo import CrmRepo
from app.services.crm_service import CrmService
from app.services.leads_store import LeadStore


def _seed(db_path: Path, leads: list[dict]) -> list[str]:
    store = LeadStore(db_path)
    hashes = []
    for lead in leads:
        _, lead_hash = store.upsert(lead)
        hashes.append(lead_hash)
    store.close()
    return hashes


def _lead(nome: str, cidade: str = "Campos do Jordão", tel: str = "+5512987654321",
          nota: float = 4.8, score: float = 80.0) -> dict:
    return {
        "place_id": f"place-{nome}",
        "nome": nome,
        "cidade": cidade,
        "tel": tel,
        "nota": nota,
        "aval": 120,
        "score": score,
    }


def _repo(db_path: Path) -> tuple[CrmRepo, int]:
    repo = CrmRepo(db_path)
    funil = repo.default_funil_id()
    assert funil is not None
    return repo, int(funil)


def _stages(repo: CrmRepo, funil: int) -> list[dict]:
    return repo.list_etapas(funil, incluir_saida=False)


# ------------------------------------------------------------------ etapas
def test_move_lead_records_history(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada A")])
    repo, funil = _repo(db_path)
    stages = _stages(repo, funil)
    assert repo.add_lead(lead_hash, funil)

    result = repo.move_lead(lead_hash, funil, stages[1]["id"])
    assert result is not None
    assert result["from_etapa_nome"] == "Novo"
    assert result["to_etapa_nome"] == "Contatado"
    card = repo.get_card(lead_hash, funil)
    assert card["etapa_id"] == stages[1]["id"]
    assert card["etapa_nome"] == "Contatado"

    # Mover para a mesma etapa não cria evento duplicado.
    assert repo.move_lead(lead_hash, funil, stages[1]["id"]) is None

    timeline = repo.timeline(lead_hash, funil)
    moves = [event for event in timeline if event["tipo"] == "etapa"]
    assert len(moves) == 1
    assert moves[0]["de"] == "Novo"
    assert moves[0]["para"] == "Contatado"
    repo.close()


def test_create_and_delete_stage_reassigns_leads(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada B")])
    repo, funil = _repo(db_path)
    stages = _stages(repo, funil)
    origem = stages[1]
    destino = stages[2]
    assert repo.add_lead(lead_hash, funil, etapa_id=origem["id"])

    extra = repo.create_etapa(funil, "Teste", tipo="ativo")
    assert repo.get_card(lead_hash, funil)["etapa_nome"] == "Contatado"

    moved = repo.delete_etapa(origem["id"], destino["id"])
    assert moved == 1
    card = repo.get_card(lead_hash, funil)
    assert card["etapa_id"] == destino["id"]
    assert card["etapa_nome"] == "Respondeu"

    timeline = repo.timeline(lead_hash, funil)
    assert any(event["tipo"] == "etapa" and event["para"] == "Respondeu"
               for event in timeline)
    assert repo.get_etapa(extra) is not None
    repo.close()


def test_rename_reorder_and_exit_stages(tmp_path):
    db_path = tmp_path / "leads.db"
    _seed(db_path, [_lead("Pousada C")])
    repo, funil = _repo(db_path)

    stages = repo.list_etapas(funil)
    assert [stage["tipo"] for stage in stages[-3:]] == ["saida"] * 3

    repo.rename_etapa(stages[0]["id"], "Novo lead")
    assert repo.get_etapa(stages[0]["id"])["nome"] == "Novo lead"

    active = _stages(repo, funil)
    repo.reorder_etapas(funil, list(reversed([s["id"] for s in active])))
    reordered = [s["id"] for s in _stages(repo, funil)]
    assert reordered == list(reversed([s["id"] for s in active]))
    repo.close()


# ---------------------------------------------------------------- contato
def test_copy_phone_records_contact_without_moving(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada D", tel="(12) 98765-4321")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)
    service = CrmService(repo, pref_getter=lambda key, default=None: False)

    result = service.copy_phone(lead_hash, funil)
    assert result["ok"] is True
    assert result["digits"] == "5512987654321"
    assert result["moved"] is False

    card = repo.get_card(lead_hash, funil)
    assert card["etapa_nome"] == "Novo"
    assert card["ultimo_contato_em"]

    timeline = repo.timeline(lead_hash, funil)
    contact = [event for event in timeline if event["tipo"] == "contato"]
    assert len(contact) == 1

    # Copiar novamente registra um novo contato, sem duplicar etapa.
    service.copy_phone(lead_hash, funil)
    timeline = repo.timeline(lead_hash, funil)
    assert len([e for e in timeline if e["tipo"] == "contato"]) == 2
    repo.close()


def test_copy_phone_auto_moves_when_enabled(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada E")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)
    service = CrmService(repo, pref_getter=lambda key, default=None: True)

    result = service.copy_phone(lead_hash, funil)
    assert result["ok"] is True
    assert result["moved"] is True
    assert repo.get_card(lead_hash, funil)["etapa_nome"] == "Contatado"
    repo.close()


def test_copy_phone_auto_move_never_goes_backward(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada Retorno")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)
    stages = _stages(repo, funil)
    repo.move_lead(lead_hash, funil, stages[3]["id"])  # Proposta
    service = CrmService(repo, pref_getter=lambda key, default=None: True)

    result = service.copy_phone(lead_hash, funil)
    assert result["ok"] is True
    assert result["moved"] is False
    assert repo.get_card(lead_hash, funil)["etapa_nome"] == "Proposta"
    repo.close()


def test_copy_phone_rejects_missing_number(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada Sem Fone", tel="0800 123 4567")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)
    service = CrmService(repo, pref_getter=lambda key, default=None: False)

    result = service.copy_phone(lead_hash, funil)
    assert result["ok"] is False
    assert result["digits"] is None
    repo.close()


def test_move_by_direction_stays_inside_active_stages(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada F")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)
    service = CrmService(repo, pref_getter=lambda key, default=None: False)

    assert service.move_by_direction(lead_hash, funil, -1) is None
    target = service.move_by_direction(lead_hash, funil, 1)
    assert target["nome"] == "Contatado"
    assert service.move_by_direction(lead_hash, funil, 1)["nome"] == "Respondeu"
    repo.close()


# ---------------------------------------------------------------- importar
def test_import_does_not_duplicate_in_same_funnel(tmp_path):
    db_path = tmp_path / "leads.db"
    hashes = _seed(db_path, [_lead("Pousada G"), _lead("Pousada H")])
    repo, funil = _repo(db_path)

    assert repo.count_import_candidates(funil) == 2
    assert repo.import_leads(funil) == 2
    assert repo.import_leads(funil) == 0
    assert repo.count_import_candidates(funil) == 0

    other = repo.create_funil("Outro funil")
    assert repo.import_leads(other, lead_hashes=hashes) == 2

    # Importação por filtro de cidade e score.
    third = repo.create_funil("Filtrado")
    assert repo.count_import_candidates(third, min_score=100) == 0
    assert repo.count_import_candidates(third, min_score=0) == 2
    repo.close()


def test_import_can_filter_by_nota(tmp_path):
    db_path = tmp_path / "leads.db"
    _seed(
        db_path,
        [
            _lead("Pousada Nota Alta", nota=4.9),
            _lead("Pousada Nota Baixa", nota=3.0),
        ],
    )
    repo, funil = _repo(db_path)

    assert repo.count_import_candidates(funil, min_nota=4.5) == 1
    assert repo.import_leads(funil, min_nota=4.5) == 1
    card = repo.list_cards(funil, repo.first_active_stage(funil)["id"])[0]
    assert card["nome"] == "Pousada Nota Alta"
    repo.close()


def test_add_lead_imports_into_first_stage(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada I")])
    repo, funil = _repo(db_path)
    first = repo.first_active_stage(funil)

    assert repo.add_lead(lead_hash, funil) is True
    assert repo.add_lead(lead_hash, funil) is False
    card = repo.get_card(lead_hash, funil)
    assert card["etapa_id"] == first["id"]
    repo.close()


# ------------------------------------------------------------------ board
def test_board_paginates_and_counts(tmp_path):
    db_path = tmp_path / "leads.db"
    hashes = _seed(
        db_path,
        [_lead("Pousada J"), _lead("Pousada K"), _lead("Pousada L")],
    )
    repo, funil = _repo(db_path)
    repo.import_leads(funil, lead_hashes=hashes)

    board = repo.board(funil, limite_por_etapa=2, incluir_saida=False)
    first = board["etapas"][0]
    assert first["total"] == 3
    assert len(board["cards"][first["id"]]) == 2

    all_cards = repo.list_cards(funil, first["id"], limit=10)
    assert len(all_cards) == 3
    assert all(card["lead_hash"] in hashes for card in all_cards)
    repo.close()


def test_board_page_returns_totals_and_limited_cards(tmp_path):
    db_path = tmp_path / "leads.db"
    hashes = _seed(
        db_path,
        [_lead("Pousada P1"), _lead("Pousada P2")],
    )
    repo, funil = _repo(db_path)
    repo.import_leads(funil, lead_hashes=hashes)

    board = repo.board_page(funil, default_limit=1)
    first = next(stage for stage in board["etapas"] if stage["tipo"] == "ativo")
    assert first["total"] == 2
    assert len(board["cards"][first["id"]]) == 1
    repo.close()


def test_list_archived_and_restore(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada Arquivada")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)

    assert repo.archive_leads(funil, [lead_hash]) == 1
    archived = repo.list_archived(funil)
    assert [card["hash"] for card in archived] == [lead_hash]

    assert repo.archive_leads(funil, [lead_hash], archived=False) == 1
    assert repo.list_archived(funil) == []
    repo.close()


def test_archive_hides_leads_but_keeps_them(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada M")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)
    first = _stages(repo, funil)[0]

    assert repo.archive_leads(funil, [lead_hash]) == 1
    assert repo.list_cards(funil, first["id"]) == []
    assert len(repo.list_cards(funil, first["id"], incluir_arquivados=True)) == 1
    assert repo.get_card(lead_hash, funil)["arquivado_em"]
    repo.close()


def test_filters_by_city_score_and_missing_contact(tmp_path):
    db_path = tmp_path / "leads.db"
    hashes = _seed(
        db_path,
        [
            _lead("Pousada N", cidade="Campos do Jordão", nota=4.9, score=90),
            _lead("Pousada O", cidade="Santo Antônio", nota=3.2, score=30),
        ],
    )
    repo, funil = _repo(db_path)
    repo.import_leads(funil, lead_hashes=hashes)
    first = _stages(repo, funil)[0]

    by_city = repo.list_cards(funil, first["id"], cidade="Campos do Jordão")
    assert [card["nome"] for card in by_city] == ["Pousada N"]

    by_nota = repo.list_cards(funil, first["id"], min_nota=4.5)
    assert [card["nome"] for card in by_nota] == ["Pousada N"]

    sem_contato = repo.list_cards(funil, first["id"], sem_contato_dias=1)
    assert len(sem_contato) == 2

    repo.registrar_contato(hashes[0], funil)
    sem_contato = repo.list_cards(funil, first["id"], sem_contato_dias=1)
    assert [card["nome"] for card in sem_contato] == ["Pousada O"]
    repo.close()


def test_followup_today_and_set_fields(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada P")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)
    first = _stages(repo, funil)[0]

    repo.set_followup(lead_hash, funil, "2000-01-01")
    assert repo.set_notas(lead_hash, funil, "Ligar amanhã") is True
    assert repo.set_pacote(lead_hash, funil, "Reels Express") is True

    due = repo.list_cards(funil, first["id"], followup_hoje=True)
    assert [card["nome"] for card in due] == ["Pousada P"]
    card = repo.get_card(lead_hash, funil)
    assert card["anotacoes"] == "Ligar amanhã"
    assert card["pacote"] == "Reels Express"

    repo.set_followup(lead_hash, funil, "2999-01-01")
    assert repo.list_cards(funil, first["id"], followup_hoje=True) == []
    repo.close()


# ----------------------------------------------------------------- grupos
def test_group_units_after_backfill(tmp_path):
    db_path = tmp_path / "leads.db"
    hashes = _seed(
        db_path,
        [
            _lead("Rede A", tel="+5512987654321"),
            _lead("Rede B", tel="(12) 98765-4321"),
        ],
    )
    repo, funil = _repo(db_path)
    assert repo.backfill_grupos() == 2
    repo.import_leads(funil, lead_hashes=hashes)

    units = repo.group_units(hashes[0], funil)
    assert [unit["nome"] for unit in units] == ["Rede B"]
    assert units[0]["etapa_nome"] == "Novo"

    card = repo.get_card(hashes[0], funil)
    assert card["grupo_total"] == 2
    repo.close()


# ---------------------------------------------------------------- modelos
def test_message_models_crud(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada Q")])
    repo, funil = _repo(db_path)

    modelo_id = repo.create_modelo("Primeiro contato", "Olá {nome} de {cidade}")
    models = repo.list_modelos()
    assert [model["nome"] for model in models] == ["Primeiro contato"]

    assert repo.update_modelo(modelo_id, corpo="Oi {nome}") is True
    assert repo.list_modelos()[0]["corpo"] == "Oi {nome}"

    service = CrmService(repo, pref_getter=lambda key, default=None: False)
    card = repo.get_card(lead_hash, funil)
    assert card is None
    text = service.render_message(
        "Olá {nome} de {cidade}, pacote {pacote} ({preco})",
        {"nome": "Pousada Q", "cidade": "Campos", "pacote": "Reels Express"},
    )
    assert text == (
        "Olá Pousada Q de Campos, pacote Reels Express (R$ 450 – R$ 600)"
    )

    assert repo.delete_modelo(modelo_id) is True
    assert repo.list_modelos() == []
    repo.close()


# ------------------------------------------------------------------ reset
def test_reset_all_clears_crm_data_but_keeps_configuration(tmp_path):
    db_path = tmp_path / "leads.db"
    (lead_hash,) = _seed(db_path, [_lead("Pousada R")])
    repo, funil = _repo(db_path)
    repo.add_lead(lead_hash, funil)
    repo.registrar_contato(lead_hash, funil)
    modelo_id = repo.create_modelo("Modelo", "Corpo")
    repo.close()

    store = LeadStore(db_path)
    assert store.reset_all() == 1
    store.close()

    repo = CrmRepo(db_path)
    assert repo.list_funis()[0]["id"] == funil
    assert len(repo.list_etapas(funil)) >= 5
    assert repo.list_modelos()[0]["id"] == modelo_id
    assert repo.timeline(lead_hash) == []
    repo.close()
