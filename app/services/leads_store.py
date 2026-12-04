"""Armazenamento local de leads em JSON, chaveado por hash determinístico."""

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from app.core.phone import classify_br_phone
from app.core.scoring import lead_score
from app.core.whatsapp import normalize_whatsapp_number
from app.data.leads_repo import LeadsRepo

APP_DIR_NAME = "DroneLeads"
LEADS_FILE = "leads.json"

STATUS_NOVO = "novo"
STATUS_TRANSFERIDO = "transferido"

_PROCESS_LOCK = threading.RLock()


def data_dir() -> Path:
    base = os.getenv("APPDATA") or os.getenv("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / APP_DIR_NAME


def leads_path() -> Path:
    return data_dir() / LEADS_FILE


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_float(value):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def _to_int(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return int(digits) if digits else 0


def to_e164_br(raw) -> str | None:
    """Converte telefone brasileiro para E.164 (+55DDDNÚMERO).

    Usa :func:`classify_br_phone`, que valida DDD, distingue fixo/móvel e
    corrige móveis legados de 8 dígitos. Retorna ``None`` para números de
    serviço (0800 etc.) ou inválidos.
    """
    return classify_br_phone(raw).e164


def _apply_phone_fields(item: dict) -> bool:
    """Preenche campos de telefone/WhatsApp em ``item``; retorna se mudou."""
    changed = False
    raw = item.get("tel_raw") or item.get("tel") or item.get("phone") or ""
    if raw and not item.get("tel_raw"):
        item["tel_raw"] = str(raw)
        changed = True
    info = classify_br_phone(raw)
    updates = {
        "tel": info.e164 or "",
        "tel_tipo": info.kind,
        "tel_corrigido": info.corrected,
        "contactavel": bool(info.e164),
    }
    if info.e164:
        updates["wpp_numero"] = info.e164
        if info.kind == "mobile":
            updates["wpp_status"] = "provavel"
            updates["wpp_fonte"] = "telefone_movel"
        elif info.kind == "landline":
            updates["wpp_status"] = "incerto"
            updates["wpp_fonte"] = "telefone_fixo"
    else:
        updates["wpp_numero"] = ""
        updates["wpp_status"] = "ausente"
        updates["wpp_fonte"] = ""

    for key, value in updates.items():
        if key.startswith("wpp_") or key == "contactavel":
            current = item.get(key)
            if current not in (None, ""):
                continue
        if item.get(key) != value:
            item[key] = value
            changed = True
    return changed


def lead_hash(lead) -> str:
    """Hash determinístico: place_id -> telefone E.164 -> url -> nome."""
    place_id = str(lead.get("place_id") or "").strip()
    if place_id:
        raw = f"place:{place_id}"
    else:
        phone = to_e164_br(lead.get("tel") or lead.get("phone") or "")
        if phone:
            raw = f"phone:{phone}"
        else:
            url = str(lead.get("url") or "").strip()
            name = " ".join(
                str(lead.get("nome") or lead.get("name") or "").strip().lower().split()
            )
            if url:
                raw = f"url:{url}"
            elif name:
                raw = f"name:{name}"
            else:
                raw = "empty"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def whatsapp_link(phone_e164: str, message: str) -> str:
    number = re.sub(r"\D", "", phone_e164 or "")
    return f"https://wa.me/{number}?text={quote(message or '')}"


class LeadStore:
    """Leads persistidos em SQLite (``%APPDATA%/DroneLeads/leads.db``).

    Mantém a API antiga baseada em ``leads.json``: se um ``leads.json`` ainda
    existir, ele é importado uma vez e renomeado para ``.bak``.
    """

    def __init__(self, path: Path | str | None = None):
        self._path = Path(path) if path else leads_path()
        self._lock = _PROCESS_LOCK
        self._db_path = self._resolve_db_path(self._path)
        self._repo = LeadsRepo(self._db_path)
        self._import_legacy_json()
        self.migrate_phones()

    @staticmethod
    def _resolve_db_path(path: Path) -> Path:
        if path.suffix == ".db":
            return path
        if path.suffix:
            return path.with_suffix(".db")
        return path / "leads.db"

    @property
    def path(self) -> Path:
        return self._path

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _backup_path(self) -> Path:
        backup = self._path.with_suffix(self._path.suffix + ".bak")
        if backup.exists():
            stamp = now_iso().replace(":", "-")
            backup = self._path.with_suffix(f"{self._path.suffix}.bak-{stamp}")
        return backup

    def _import_legacy_json(self) -> int:
        """Importa ``leads.json`` (se existir) e o renomeia para ``.bak``."""
        if not self._path.exists() or self._path.suffix != ".json":
            return 0
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return 0
        if not isinstance(raw, dict) or not isinstance(raw.get("leads"), dict):
            return 0

        imported = 0
        for key, lead in raw["leads"].items():
            if not isinstance(lead, dict):
                continue
            item = self._normalize(lead)
            self._repo.import_lead(str(key), item)
            imported += 1
        for capture in raw.get("captures") or []:
            if isinstance(capture, dict):
                self._repo.import_capture(capture)
        try:
            os.replace(self._path, self._backup_path())
        except OSError:
            pass
        return imported

    def reload(self) -> "LeadStore":
        return self

    def close(self) -> None:
        self._repo.close()

    def migrate_phones(self) -> int:
        """Classifica telefones de leads antigos; idempotente e não re-chaveia."""
        return self._repo.migrate_phones(_apply_phone_fields)

    def keys(self) -> set[str]:
        return self._repo.keys()

    def get_by_place_id(self, place_id) -> dict | None:
        return self._repo.get_by_place_id(place_id)

    def get_by_hash(self, key: str) -> dict | None:
        return self._repo.get_by_hash(key)

    def apply_site_probe(self, lead: dict, probe: dict) -> dict | None:
        """Mescla contatos achados no site em um lead existente e recalcula score."""
        key = str(lead.get("hash") or "").strip()
        current = self._repo.get_by_hash(key) if key else None
        if current is None:
            return None
        item = dict(current)
        numbers = [
            number
            for raw in (probe.get("numbers") or [])
            if (number := normalize_whatsapp_number(raw))
        ]
        if numbers:
            item["wpp_numeros_site"] = numbers
            item["wpp_numero"] = numbers[0]
            item["wpp_status"] = "confirmado_site"
            item["wpp_fonte"] = "site"
            item["contactavel"] = True
        instagram = [
            str(handle).strip().lstrip("@")
            for handle in (probe.get("instagram") or [])
            if str(handle or "").strip()
        ]
        if instagram:
            item["instagram"] = instagram[0]
            item["instagram_perfis"] = instagram
        emails = [
            str(email).strip()
            for email in (probe.get("emails") or [])
            if str(email or "").strip()
        ]
        if emails:
            item["email"] = emails[0]
            item["emails"] = emails
        item["site_probe_at"] = now_iso()
        item = self._normalize(item)
        item["hash"] = key
        self._repo.update_lead(item)
        return item

    def leads_needing_site_probe(
        self, max_age_days: int = 30, limit: int | None = None
    ) -> list[dict]:
        """Leads com site que ainda não tiveram contatos sondados (ou expiraram)."""
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=max(int(max_age_days), 0))
        ).isoformat(timespec="seconds")
        pending: list[dict] = []
        for lead in self.leads():
            if not str(lead.get("site") or "").strip():
                continue
            if (
                lead.get("instagram")
                and (lead.get("email") or lead.get("emails"))
                and lead.get("wpp_status") == "confirmado_site"
            ):
                continue
            probed_at = str(lead.get("site_probe_at") or "")
            if probed_at and probed_at >= cutoff:
                continue
            pending.append(lead)
            if limit and len(pending) >= int(limit):
                break
        return pending

    def touch_card(self, place_id, card: dict) -> bool:
        """Atualiza só os dados baratos do card, sem reabrir o detalhe."""
        return self._repo.touch_card(place_id, card, now_iso())

    def leads(self) -> list[dict]:
        """Leads ordenados do mais recente para o mais antigo."""
        return self._repo.leads()

    def stats(self) -> dict:
        return self._repo.stats()

    def _normalize(self, lead: dict) -> dict:
        item = dict(lead)
        item["nome"] = str(item.get("nome") or item.get("name") or "").strip()
        item["cidade"] = str(item.get("cidade") or item.get("city") or "").strip()
        item["endereco"] = str(
            item.get("endereco") or item.get("address") or ""
        ).strip()
        item["url"] = str(item.get("url") or "").strip()
        item["place_id"] = str(item.get("place_id") or "").strip()
        item["tel_raw"] = str(
            item.get("tel") or item.get("phone") or item.get("tel_raw") or ""
        ).strip()
        _apply_phone_fields(item)
        item["site"] = str(item.get("site") or item.get("website") or "").strip()
        item["categoria"] = str(item.get("categoria") or "").strip()
        if item.get("nivel_preco") is not None:
            try:
                item["nivel_preco"] = int(item["nivel_preco"])
            except (TypeError, ValueError):
                item["nivel_preco"] = None
        item["nota"] = round(_to_float(item.get("nota") or item.get("rating")), 1)
        item["aval"] = _to_int(item.get("aval") or item.get("reviews"))
        item["score"] = lead_score(item)
        item["hash"] = lead_hash(item)
        item["status"] = item.get("status") or STATUS_NOVO
        return item

    def upsert(self, lead: dict) -> tuple[str, str]:
        """Insere ou atualiza um lead. Retorna ``("new"|"duplicate", hash)``."""
        item = self._normalize(lead)
        item["last_seen"] = now_iso()
        return self._repo.upsert(item)

    def mark_all_novo_as_transferido(self) -> int:
        return self._repo.mark_all_novo_as_transferido(
            STATUS_NOVO, STATUS_TRANSFERIDO
        )

    def reset_all(self) -> int:
        """Apaga leads, cache ``places_raw`` e histórico de capturas."""
        return self._repo.reset_all()

    def cache_cards(self, cards: list[dict]) -> int:
        return self._repo.cache_cards(cards, now_iso())

    def cached_cards(
        self, min_rating: float = 0.0, min_reviews: int = 0
    ) -> list[dict]:
        return self._repo.cached_cards(min_rating, min_reviews)

    def raw_count(self) -> int:
        return self._repo.raw_count()

    def last_center_for(self, location: str) -> tuple[float, float] | None:
        return self._repo.last_center_for(location)

    def start_capture(self, params: dict) -> int:
        return self._repo.start_capture(params, now_iso())

    def finish_capture(self, capture_id: int, stats: dict) -> None:
        self._repo.finish_capture(capture_id, stats, now_iso())

    def reopen_capture(self, capture_id: int) -> None:
        self._repo.reopen_capture(capture_id)

    def completed_cell_runs(self, capture_id: int) -> dict[tuple[str, str], dict]:
        return self._repo.completed_cell_runs(capture_id)

    def record_cell_run(
        self,
        capture_id: int,
        term: str,
        cell_key: str,
        n_cards: int,
        n_new: int,
        exhausted: bool,
        capped: bool,
        error: str = "",
    ) -> None:
        self._repo.record_cell_run(
            capture_id, term, cell_key, n_cards, n_new, exhausted, capped, error
        )

    def completed_cells(self, capture_id: int) -> set[tuple[str, str]]:
        return self._repo.completed_cells(capture_id)

    def recent_completed_cells(self, max_age_days: int = 14) -> set[tuple[str, str]]:
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=max_age_days)
        ).isoformat(timespec="seconds")
        return self._repo.recent_completed_cells(cutoff)

    def mark_empty_cell(
        self, capture_id: int | None, cell_key: str, term: str
    ) -> None:
        self._repo.mark_empty_cell(capture_id, cell_key, term, now_iso())

    def recent_empty_cells(self, max_age_days: int = 14) -> set[str]:
        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=max(int(max_age_days), 0))
        ).isoformat(timespec="seconds")
        return self._repo.recent_empty_cells(cutoff)

    def last_interrupted_capture(self) -> dict | None:
        return self._repo.last_interrupted_capture()

    def recent_capture_types(self, limit: int = 5) -> list[str]:
        return self._repo.recent_capture_types(limit=limit)

    def record_capture(self, params: dict, stats: dict) -> None:
        self._repo.record_capture(params, stats, now_iso())
