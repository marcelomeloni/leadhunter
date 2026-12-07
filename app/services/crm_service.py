"""Serviço de negociação: regras do kanban sobre o :class:`CrmRepo`."""

from __future__ import annotations

from pathlib import Path

from app.core.packages import package_price, render_message
from app.core.phone import whatsapp_digits
from app.data.crm_repo import CrmRepo
from app.storage import get_pref

AUTO_MOVE_STAGE = "Contatado"


def default_crm_db_path() -> Path:
    """Resolve o mesmo ``leads.db`` usado pelo :class:`LeadStore`."""
    from app.services.leads_store import LeadStore, leads_path

    return LeadStore._resolve_db_path(leads_path())


class CrmService:
    def __init__(self, repo: CrmRepo, pref_getter=get_pref):
        self.repo = repo
        self._pref_getter = pref_getter

    # ---------------------------------------------------------------- funis
    def funis(self, incluir_arquivados: bool = False) -> list[dict]:
        return self.repo.list_funis(incluir_arquivados=incluir_arquivados)

    def ensure_funil(self) -> int:
        funil_id = self.repo.default_funil_id()
        if funil_id is not None:
            return funil_id
        return self.repo.create_funil("Meu funil")

    def create_funil(self, nome: str, etapas=None) -> int:
        return self.repo.create_funil(nome, etapas=etapas)

    def etapas(self, funil_id: int, incluir_saida: bool = True) -> list[dict]:
        return self.repo.list_etapas(funil_id, incluir_saida=incluir_saida)

    def board(self, funil_id: int, **filters) -> dict:
        return self.repo.board(funil_id, **filters)

    def board_page(self, funil_id: int, limits: dict | None = None, **filters) -> dict:
        return self.repo.board_page(funil_id, limits=limits, **filters)

    def board_page_limited(
        self,
        funil_id: int,
        limits: dict | None = None,
        default_limit: int = 25,
        **filters,
    ) -> dict:
        return self.repo.board_page(
            funil_id, limits=limits, default_limit=default_limit, **filters
        )

    def counts(self, funil_id: int, **filters) -> list[dict]:
        return self.repo.counts_by_stage(funil_id, **filters)

    # ---------------------------------------------------------------- cards
    def copy_phone(self, lead_hash: str, funil_id: int) -> dict:
        """Copia os dígitos e registra o contato, movendo só se configurado."""
        card = self.repo.get_card(lead_hash, funil_id)
        if card is None:
            return {"ok": False, "message": "Lead não encontrado neste funil.",
                    "digits": None, "moved": False}
        digits = whatsapp_digits(card.get("wpp_numero") or card.get("tel"))
        if not digits:
            return {"ok": False, "message": "Sem telefone válido para copiar.",
                    "digits": None, "moved": False}

        move_to = None
        if bool(self._pref_getter("auto_move_on_copy", False)):
            stages = self.repo.list_etapas(funil_id, incluir_saida=False)
            current_index = next(
                (
                    index
                    for index, stage in enumerate(stages)
                    if int(stage["id"]) == int(card["etapa_id"])
                ),
                None,
            )
            if current_index is not None:
                target_index = next(
                    (
                        index
                        for index, stage in enumerate(stages)
                        if stage["nome"].casefold() == AUTO_MOVE_STAGE.casefold()
                    ),
                    None,
                )
                # Se a etapa "Contatado" foi renomeada, usa a segunda etapa
                # ativa como destino padrão.
                if target_index is None and len(stages) > 1:
                    target_index = 1
                # Só avança; nunca move um lead de Proposta/Fechado/saída
                # de volta para "Contatado".
                if target_index is not None and current_index < target_index:
                    move_to = int(stages[target_index]["id"])

        result = self.repo.registrar_contato(
            lead_hash,
            funil_id,
            nota="Telefone copiado",
            mover_para_etapa_id=move_to,
        )
        return {
            "ok": True,
            "message": "Telefone copiado",
            "digits": digits,
            "moved": bool(result.get("moved")),
            "from_etapa_id": result.get("from_etapa_id"),
            "to_etapa_id": result.get("to_etapa_id"),
            "previous_contato": result.get("previous_contato"),
        }

    def undo_copy(self, lead_hash: str, funil_id: int) -> dict | None:
        return self.repo.undo_last_contact(lead_hash, funil_id)

    def move_lead(self, lead_hash: str, funil_id: int, etapa_id: int) -> dict | None:
        return self.repo.move_lead(lead_hash, funil_id, etapa_id)

    def move_by_direction(
        self, lead_hash: str, funil_id: int, direction: int
    ) -> dict | None:
        """Move uma etapa para a esquerda/direita entre as etapas ativas."""
        stages = self.repo.list_etapas(funil_id, incluir_saida=False)
        card = self.repo.get_card(lead_hash, funil_id)
        if card is None or not stages:
            return None
        index = next(
            (i for i, stage in enumerate(stages)
             if int(stage["id"]) == int(card["etapa_id"])),
            None,
        )
        if index is None:
            return None
        target = index + (1 if direction > 0 else -1)
        if target < 0 or target >= len(stages):
            return None
        moved = self.repo.move_lead(lead_hash, funil_id, int(stages[target]["id"]))
        if moved:
            return {**stages[target], "from_etapa_id": moved["from_etapa_id"]}
        return None

    def bulk_move(
        self, funil_id: int, lead_hashes: list[str], etapa_id: int
    ) -> dict:
        return self.repo.move_leads(funil_id, lead_hashes, etapa_id)

    def archive(self, funil_id: int, lead_hashes: list[str]) -> int:
        return self.repo.archive_leads(funil_id, lead_hashes, archived=True)

    def restore(self, funil_id: int, lead_hashes: list[str]) -> int:
        return self.repo.archive_leads(funil_id, lead_hashes, archived=False)

    def archived(self, funil_id: int, limit: int = 200) -> list[dict]:
        return self.repo.list_archived(funil_id, limit=limit)

    # ---------------------------------------------------------------- importar
    def count_import_candidates(self, funil_id: int, **filters) -> int:
        return self.repo.count_import_candidates(funil_id, **filters)

    def import_candidates(self, funil_id: int, **filters) -> list[dict]:
        return self.repo.import_candidates(funil_id, **filters)

    def import_leads(
        self, funil_id: int, lead_hashes: list[str] | None = None, **filters
    ) -> int:
        return self.repo.import_leads(
            funil_id, lead_hashes=lead_hashes, **filters
        )

    def cidades(self) -> list[str]:
        return self.repo.list_lead_cidades()

    # ---------------------------------------------------------------- detalhe
    def get_card(self, lead_hash: str, funil_id: int) -> dict | None:
        return self.repo.get_card(lead_hash, funil_id)

    def timeline(self, lead_hash: str, funil_id: int | None = None) -> list[dict]:
        return self.repo.timeline(lead_hash, funil_id)

    def group_units(self, lead_hash: str, funil_id: int) -> list[dict]:
        return self.repo.group_units(lead_hash, funil_id)

    def auto_move_on_copy(self) -> bool:
        return bool(self._pref_getter("auto_move_on_copy", False))

    # ---------------------------------------------------------------- mensagens
    def render_message(
        self,
        corpo: str,
        card: dict,
        pacote: str | None = None,
        preco: str | None = None,
    ) -> str:
        return render_message(corpo, card, pacote=pacote, preco=preco)

    def pacote_preco(self, pacote: str | None) -> str:
        return package_price(pacote)
