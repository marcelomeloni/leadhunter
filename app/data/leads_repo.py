"""Repositório SQLite de leads e capturas (sem UI, sem Playwright)."""

import json
import sqlite3
import threading
from pathlib import Path

from app.data.db import connect

_COLUMNS = (
    "hash",
    "place_id",
    "nome",
    "cidade",
    "endereco",
    "nota",
    "aval",
    "categoria",
    "nivel_preco",
    "tel",
    "tel_tipo",
    "wpp_numero",
    "wpp_status",
    "wpp_fonte",
    "site",
    "site_dominio",
    "url",
    "score",
    "grupo_id",
    "status",
    "created_at",
    "last_seen",
    "last_detail_at",
    "data_json",
)


def _as_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _row_to_lead(row) -> dict:
    data = json.loads(row["data_json"] or "{}")
    data["hash"] = row["hash"]
    if row["status"]:
        data["status"] = row["status"]
    return data


class LeadsRepo:
    """Persistência transacional em SQLite, mantendo o dict completo em JSON."""

    def __init__(self, db_path: Path | str):
        self.path = Path(db_path)
        self._lock = threading.RLock()
        self._conn = connect(self.path)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------------------------------------------------------- escrita
    def _values(self, key: str, item: dict) -> tuple:
        place_id = str(item.get("place_id") or "").strip() or None
        data = dict(item)
        data["hash"] = key
        return (
            key,
            place_id,
            data.get("nome") or "",
            data.get("cidade") or "",
            data.get("endereco") or "",
            _as_float(data.get("nota")),
            _as_int(data.get("aval")),
            data.get("categoria"),
            _as_int(data.get("nivel_preco")),
            data.get("tel"),
            data.get("tel_tipo"),
            data.get("wpp_numero"),
            data.get("wpp_status"),
            data.get("wpp_fonte"),
            data.get("site"),
            data.get("site_dominio"),
            data.get("url"),
            _as_float(data.get("score")),
            data.get("grupo_id"),
            data.get("status") or "novo",
            data.get("created_at"),
            data.get("last_seen"),
            data.get("last_detail_at"),
            json.dumps(data, ensure_ascii=False),
        )

    def _write(self, key: str, item: dict) -> str:
        values = self._values(key, item)
        placeholders = ",".join("?" for _ in _COLUMNS)
        updates = ",".join(
            f"{column}=excluded.{column}"
            for column in _COLUMNS
            if column not in ("hash", "created_at")
        )
        sql = (
            f"INSERT INTO leads ({','.join(_COLUMNS)}) VALUES ({placeholders}) "
            f"ON CONFLICT(hash) DO UPDATE SET {updates}"
        )
        try:
            self._conn.execute(sql, values)
        except sqlite3.IntegrityError:
            row = self._conn.execute(
                "SELECT hash FROM leads WHERE place_id=?", (values[1],)
            ).fetchone()
            if row is None:
                raise
            key = row["hash"]
            values = self._values(key, item)
            self._conn.execute(sql, values)
        self._conn.commit()
        return key

    def upsert(self, item: dict) -> tuple[str, str]:
        key = str(item.get("hash") or "").strip()
        if not key:
            raise ValueError("lead sem hash")
        stamp = str(item.get("last_seen") or "")
        with self._lock:
            row = self._conn.execute(
                "SELECT hash, data_json, status FROM leads WHERE hash=?", (key,)
            ).fetchone()
            if row is None:
                existing = None
            else:
                existing = _row_to_lead(row)
            if existing is not None:
                existing["last_seen"] = stamp
                existing["last_detail_at"] = stamp
                for field in ("nota", "aval", "score"):
                    if item.get(field) is not None:
                        existing[field] = item[field]
                for field in (
                    "tel",
                    "tel_raw",
                    "tel_tipo",
                    "tel_corrigido",
                    "wpp_numero",
                    "wpp_status",
                    "wpp_fonte",
                    "contactavel",
                    "site",
                    "endereco",
                    "cidade",
                    "categoria",
                    "nivel_preco",
                    "url",
                    "place_id",
                    "nome",
                ):
                    if not existing.get(field) and item.get(field):
                        existing[field] = item[field]
                existing["hash"] = key
                self._write(key, existing)
                return "duplicate", key
            item = dict(item)
            item["hash"] = key
            item.setdefault("created_at", stamp)
            item.setdefault("last_seen", stamp)
            item.setdefault("last_detail_at", stamp)
            self._write(key, item)
            return "new", key

    def import_lead(self, key: str, item: dict) -> None:
        """Importa um lead preservando a chave original do ``leads.json``."""
        with self._lock:
            item = dict(item)
            item["hash"] = key
            self._write(key, item)

    def touch_card(self, place_id, card: dict, stamp: str) -> bool:
        place_id = str(place_id or "").strip()
        if not place_id:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT data_json, status, hash FROM leads "
                "WHERE place_id=? LIMIT 1",
                (place_id,),
            ).fetchone()
            if row is None:
                return False
            lead = _row_to_lead(row)
            for field in ("nota", "aval"):
                value = card.get(field)
                if value:
                    lead[field] = (
                        round(_as_float(value) or 0.0, 1)
                        if field == "nota"
                        else _as_int(value) or 0
                    )
            lead["last_seen"] = stamp
            self._write(lead["hash"], lead)
            return True

    def mark_all_novo_as_transferido(self, status_novo: str, status_transferido: str) -> int:
        changed = 0
        with self._lock:
            rows = self._conn.execute(
                "SELECT data_json, status, hash FROM leads WHERE status=?",
                (status_novo,),
            ).fetchall()
            for row in rows:
                lead = _row_to_lead(row)
                lead["status"] = status_transferido
                self._write(lead["hash"], lead)
                changed += 1
        return changed

    def reset_all(self) -> int:
        """Apaga leads, cache ``places_raw``, capturas e histórico do CRM.

        Funis, etapas e modelos de mensagem são configuração e permanecem.
        """
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS n FROM leads").fetchone()
            removed = int(row["n"]) if row else 0
            for table in (
                "eventos",
                "lead_funil",
                "outreach",
                "cell_runs",
                "empty_cells",
                "captures",
                "places_raw",
                "leads",
            ):
                self._conn.execute(f"DELETE FROM {table}")
            self._conn.commit()
        return removed

    def migrate_phones(self, apply_fields) -> int:
        changed = 0
        with self._lock:
            rows = self._conn.execute(
                "SELECT data_json, status, hash FROM leads"
            ).fetchall()
            for row in rows:
                lead = _row_to_lead(row)
                if apply_fields(lead):
                    self._write(lead["hash"], lead)
                    changed += 1
        return changed

    def import_capture(self, entry: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO captures (started_at, finished_at, params_json, "
                "stats_json, stopped) VALUES (?, ?, ?, ?, ?)",
                (
                    entry.get("started_at"),
                    entry.get("finished_at"),
                    json.dumps(entry.get("params") or {}, ensure_ascii=False),
                    json.dumps(entry.get("stats") or {}, ensure_ascii=False),
                    int(bool((entry.get("stats") or {}).get("stopped"))),
                ),
            )
            self._conn.commit()

    def cache_cards(self, cards: list[dict], stamp: str) -> int:
        """Grava todos os cards brutos em ``places_raw`` (cache pré-filtro)."""
        written = 0
        with self._lock:
            for card in cards:
                key = str(card.get("place_id") or card.get("url") or "").strip()
                if not key:
                    continue
                self._conn.execute(
                    "INSERT INTO places_raw (place_id, url, nome, lat, lng, nota, "
                    "aval, categoria, card_text, first_seen, last_seen) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(place_id) DO UPDATE SET "
                    "url=COALESCE(excluded.url, places_raw.url), "
                    "nome=COALESCE(excluded.nome, places_raw.nome), "
                    "lat=COALESCE(excluded.lat, places_raw.lat), "
                    "lng=COALESCE(excluded.lng, places_raw.lng), "
                    "nota=COALESCE(excluded.nota, places_raw.nota), "
                    "aval=COALESCE(excluded.aval, places_raw.aval), "
                    "categoria=COALESCE(excluded.categoria, places_raw.categoria), "
                    "card_text=COALESCE(excluded.card_text, places_raw.card_text), "
                    "last_seen=excluded.last_seen",
                    (
                        key,
                        card.get("url"),
                        card.get("nome"),
                        _as_float(card.get("lat")),
                        _as_float(card.get("lng")),
                        _as_float(card.get("nota")),
                        _as_int(card.get("aval")),
                        card.get("categoria"),
                        card.get("card_text"),
                        stamp,
                        stamp,
                    ),
                )
                written += 1
            self._conn.commit()
        return written

    def cached_cards(
        self, min_rating: float = 0.0, min_reviews: int = 0
    ) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM places_raw "
                "WHERE COALESCE(nota, 0) >= ? AND COALESCE(aval, 0) >= ? "
                "ORDER BY COALESCE(nota, 0) DESC, COALESCE(aval, 0) DESC",
                (float(min_rating), int(min_reviews)),
            ).fetchall()
        return [dict(row) for row in rows]

    def raw_count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS total FROM places_raw"
            ).fetchone()
        return int(row["total"]) if row else 0

    def last_center_for(self, location: str) -> tuple[float, float] | None:
        target = str(location or "").strip().casefold()
        if not target:
            return None
        with self._lock:
            rows = self._conn.execute(
                "SELECT params_json, stats_json FROM captures "
                "ORDER BY id DESC LIMIT 50"
            ).fetchall()
        for row in rows:
            try:
                params = json.loads(row["params_json"] or "{}")
                stats = json.loads(row["stats_json"] or "{}")
            except ValueError:
                continue
            loc = str(params.get("location") or "").strip().casefold()
            if loc != target:
                continue
            center = stats.get("center")
            if isinstance(center, dict) and "lat" in center and "lng" in center:
                lat = _as_float(center["lat"])
                lng = _as_float(center["lng"])
                if lat is not None and lng is not None:
                    return (lat, lng)
        return None

    def start_capture(self, params: dict, stamp: str) -> int:
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO captures (started_at, params_json, stopped) "
                "VALUES (?, ?, 0)",
                (stamp, json.dumps(params, ensure_ascii=False)),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def finish_capture(self, capture_id: int, stats: dict, stamp: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE captures SET finished_at=?, stats_json=?, stopped=? "
                "WHERE id=?",
                (
                    stamp,
                    json.dumps(stats, ensure_ascii=False),
                    int(bool(stats.get("stopped"))),
                    int(capture_id),
                ),
            )
            self._conn.commit()

    def reopen_capture(self, capture_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE captures SET finished_at=NULL, stopped=0 WHERE id=?",
                (int(capture_id),),
            )
            self._conn.commit()

    def record_cell_run(
        self,
        capture_id: int,
        term: str,
        cell_key: str,
        n_cards: int,
        n_new: int,
        exhausted: bool,
        capped: bool,
        error: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO cell_runs (capture_id, term, cell_key, n_cards, "
                "n_new, exhausted, capped, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(capture_id, term, cell_key) DO UPDATE SET "
                "n_cards=excluded.n_cards, n_new=excluded.n_new, "
                "exhausted=excluded.exhausted, capped=excluded.capped, "
                "error=excluded.error",
                (
                    int(capture_id),
                    term,
                    cell_key,
                    int(n_cards),
                    int(n_new),
                    int(bool(exhausted)),
                    int(bool(capped)),
                    error or None,
                ),
            )
            self._conn.commit()

    def completed_cell_runs(self, capture_id: int) -> dict[tuple[str, str], dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT term, cell_key, n_cards, n_new, exhausted, capped "
                "FROM cell_runs WHERE capture_id=? AND (error IS NULL OR error='')",
                (int(capture_id),),
            ).fetchall()
        return {
            (row["term"].casefold(), row["cell_key"]): dict(row)
            for row in rows
        }

    def mark_empty_cell(
        self, capture_id: int | None, cell_key: str, term: str, stamp: str
    ) -> None:
        """Registra no cache que a célula não tem resultados para os termos líderes."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO empty_cells (cell_key, capture_id, term, created_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(cell_key) DO UPDATE SET "
                "capture_id=excluded.capture_id, term=excluded.term, "
                "created_at=excluded.created_at",
                (str(cell_key), capture_id, term, stamp),
            )
            self._conn.commit()

    def recent_empty_cells(self, cutoff_iso: str) -> set[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT cell_key FROM empty_cells WHERE created_at >= ?",
                (str(cutoff_iso),),
            ).fetchall()
        return {str(row["cell_key"]) for row in rows}

    def completed_cells(self, capture_id: int) -> set[tuple[str, str]]:
        return set(self.completed_cell_runs(capture_id))

    def recent_completed_cells(self, cutoff_iso: str) -> set[tuple[str, str]]:
        """Retorna ``(term_cf, cell_key)`` concluídos sem erro desde ``cutoff_iso``."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT r.term, r.cell_key "
                "FROM cell_runs r "
                "JOIN captures c ON c.id = r.capture_id "
                "WHERE (r.error IS NULL OR r.error='') "
                "AND COALESCE(c.finished_at, c.started_at) >= ?",
                (str(cutoff_iso),),
            ).fetchall()
        return {(row["term"].casefold(), row["cell_key"]) for row in rows}

    def last_interrupted_capture(self) -> dict | None:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM captures ORDER BY id DESC LIMIT 10"
            ).fetchall()
        for row in rows:
            try:
                params = json.loads(row["params_json"] or "{}")
            except ValueError:
                params = {}
            if params.get("from_cache"):
                continue
            if row["finished_at"] is None or bool(row["stopped"]):
                item = dict(row)
                item["params"] = params
                item.pop("params_json", None)
                item.pop("stats_json", None)
                return item
            return None
        return None

    def recent_capture_types(self, limit: int = 5) -> list[str]:
        """Retorna tipos únicos usados nas últimas ``limit`` captações."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT params_json FROM captures ORDER BY id DESC LIMIT ?",
                (max(int(limit), 1),),
            ).fetchall()
        out: list[str] = []
        seen: set[str] = set()
        for row in rows:
            try:
                params = json.loads(row["params_json"] or "{}")
            except ValueError:
                continue
            for raw in params.get("types") or []:
                term = " ".join(str(raw or "").strip().split())
                if term and term.casefold() not in seen:
                    seen.add(term.casefold())
                    out.append(term)
        return out

    def record_capture(self, params: dict, stats: dict, stamp: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO captures (finished_at, params_json, stats_json, stopped) "
                "VALUES (?, ?, ?, ?)",
                (
                    stamp,
                    json.dumps(params, ensure_ascii=False),
                    json.dumps(stats, ensure_ascii=False),
                    int(bool(stats.get("stopped"))),
                ),
            )
            self._conn.execute(
                "DELETE FROM captures WHERE id NOT IN "
                "(SELECT id FROM captures ORDER BY id DESC LIMIT 50)"
            )
            self._conn.commit()

    # ---------------------------------------------------------------- leitura
    def keys(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute("SELECT hash FROM leads").fetchall()
        return {row["hash"] for row in rows}

    def leads(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT data_json, status, hash FROM leads "
                "ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [_row_to_lead(row) for row in rows]

    def get_by_place_id(self, place_id) -> dict | None:
        place_id = str(place_id or "").strip()
        if not place_id:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT data_json, status, hash FROM leads "
                "WHERE place_id=? LIMIT 1",
                (place_id,),
            ).fetchone()
        return _row_to_lead(row) if row else None

    def get_by_hash(self, key: str) -> dict | None:
        key = str(key or "").strip()
        if not key:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT data_json, status, hash FROM leads WHERE hash=? LIMIT 1",
                (key,),
            ).fetchone()
        return _row_to_lead(row) if row else None

    def update_lead(self, item: dict) -> None:
        """Sobrescreve os dados de um lead existente, preservando a chave."""
        key = str(item.get("hash") or "").strip()
        if not key:
            return
        with self._lock:
            self._write(key, item)

    def stats(self) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS total FROM leads GROUP BY status"
            ).fetchall()
        counts = {row["status"]: row["total"] for row in rows}
        return {
            "total": sum(counts.values()),
            "novo": counts.get("novo", 0),
            "transferido": counts.get("transferido", 0),
        }
