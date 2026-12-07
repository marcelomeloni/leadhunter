"""Repositório SQLite do funil de negociação (kanban local).

Sem UI e sem Playwright. Toda a escrita passa por transações curtas e a chave
do lead é o mesmo ``hash`` da tabela ``leads``. O mesmo lead pode aparecer em
funis diferentes, mas nunca duplicado dentro do mesmo funil (PK composta).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.core.phone import classify_br_phone
from app.data.db import connect
from app.data.migrations import DEFAULT_ACTIVE_STAGES, DEFAULT_EXIT_STAGES

# Domínios que não identificam uma rede de estabelecimentos (agregadores,
# redes sociais e construtores de site) e por isso não viram ``grupo_id``.
IGNORED_GROUP_DOMAINS = {
    "airbnb.com",
    "airbnb.com.br",
    "bit.ly",
    "blogspot.com",
    "booking.com",
    "decolar.com",
    "facebook.com",
    "goo.gl",
    "google.com",
    "hoteis.com",
    "hotels.com",
    "ifood.com.br",
    "instagram.com",
    "linktr.ee",
    "mercadolivre.com.br",
    "sites.google.com",
    "shopee.com.br",
    "tripadvisor.com",
    "trivago.com",
    "wa.me",
    "whatsapp.com",
    "wixsite.com",
    "wordpress.com",
}

UNSET = object()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_iso() -> str:
    return date.today().isoformat()


def _clean_name(value) -> str:
    return " ".join(str(value or "").split())


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_domain(raw) -> str | None:
    text = str(raw or "").strip().lower()
    if not text:
        return None
    text = re.sub(r"^[a-z]+://", "", text)
    text = text.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    text = text.split("@")[-1]
    if text.startswith("www."):
        text = text[4:]
    return text or None


def _ignored_domain(domain: str) -> bool:
    return any(
        domain == blocked or domain.endswith(f".{blocked}")
        for blocked in IGNORED_GROUP_DOMAINS
    )


def _phone_key(raw) -> str | None:
    info = classify_br_phone(raw)
    if info.e164:
        return info.e164.lstrip("+")
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits if len(digits) >= 10 else None


def backfill_grupo_ids(conn: sqlite3.Connection) -> int:
    """Agrupa leads por site ou telefone compartilhado (idempotente).

    Só cria grupo quando há pelo menos duas unidades com o mesmo domínio
    próprio ou o mesmo telefone. Não sobrescreve ``grupo_id`` já existente.
    """
    rows = conn.execute(
        "SELECT hash, tel, wpp_numero, site, site_dominio, grupo_id, data_json "
        "FROM leads"
    ).fetchall()
    if not rows:
        return 0

    by_domain: dict[str, list[str]] = {}
    by_phone: dict[str, list[str]] = {}
    existing: set[str] = set()

    for row in rows:
        lead_hash = str(row["hash"])
        if str(row["grupo_id"] or "").strip():
            existing.add(lead_hash)
        domain = _normalize_domain(row["site_dominio"] or row["site"])
        if domain and not _ignored_domain(domain):
            by_domain.setdefault(domain, []).append(lead_hash)
        phone = _phone_key(row["tel"] or row["wpp_numero"])
        if phone:
            by_phone.setdefault(phone, []).append(lead_hash)

    assignments: dict[str, str] = {}
    for domain, hashes in by_domain.items():
        unique = sorted(set(hashes))
        if len(unique) < 2:
            continue
        group_id = "site-" + hashlib.sha1(domain.encode("utf-8")).hexdigest()[:10]
        for lead_hash in unique:
            assignments.setdefault(lead_hash, group_id)
    for phone, hashes in by_phone.items():
        unique = sorted(set(hashes))
        if len(unique) < 2:
            continue
        group_id = "tel-" + hashlib.sha1(phone.encode("utf-8")).hexdigest()[:10]
        for lead_hash in unique:
            assignments.setdefault(lead_hash, group_id)

    updated = 0
    for lead_hash, group_id in assignments.items():
        if lead_hash in existing:
            continue
        row = conn.execute(
            "SELECT data_json FROM leads WHERE hash=?", (lead_hash,)
        ).fetchone()
        if row is None:
            continue
        try:
            data = json.loads(row["data_json"] or "{}")
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        data["grupo_id"] = group_id
        conn.execute(
            "UPDATE leads SET grupo_id=?, data_json=? WHERE hash=?",
            (group_id, json.dumps(data, ensure_ascii=False), lead_hash),
        )
        updated += 1
    if updated:
        conn.commit()
    return updated


class CrmRepo:
    """Persistência do kanban: funis, etapas, cards, histórico e modelos."""

    def __init__(self, db_path: Path | str):
        self.path = Path(db_path)
        self._lock = threading.RLock()
        self._conn = connect(self.path)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------------------------------------------------------------- funis
    def list_funis(self, incluir_arquivados: bool = False) -> list[dict]:
        sql = "SELECT id, nome, criado_em, arquivado_em FROM funis"
        if not incluir_arquivados:
            sql += " WHERE arquivado_em IS NULL"
        sql += " ORDER BY id"
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql).fetchall()]

    def get_funil(self, funil_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, nome, criado_em, arquivado_em FROM funis WHERE id=?",
                (int(funil_id),),
            ).fetchone()
        return dict(row) if row else None

    def default_funil_id(self) -> int | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM funis WHERE arquivado_em IS NULL "
                "ORDER BY id LIMIT 1"
            ).fetchone()
        return int(row["id"]) if row else None

    def create_funil(self, nome: str, etapas=None) -> int:
        nome = _clean_name(nome)
        if not nome:
            raise ValueError("Informe um nome para o funil.")
        stamp = now_iso()
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO funis (nome, criado_em) VALUES (?, ?)",
                (nome, stamp),
            )
            funil_id = int(cursor.lastrowid)
            self._create_stages(funil_id, etapas, stamp)
            self._conn.commit()
            return funil_id

    def rename_funil(self, funil_id: int, nome: str) -> bool:
        nome = _clean_name(nome)
        if not nome:
            raise ValueError("Informe um nome para o funil.")
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE funis SET nome=? WHERE id=?", (nome, int(funil_id))
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def archive_funil(self, funil_id: int, arquivar: bool = True) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE funis SET arquivado_em=? WHERE id=?",
                (now_iso() if arquivar else None, int(funil_id)),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def _create_stages(self, funil_id: int, etapas, stamp: str) -> None:
        active = etapas if etapas is not None else DEFAULT_ACTIVE_STAGES
        used: set[str] = set()
        ordem = 0
        for item in active:
            if isinstance(item, dict):
                nome = item.get("nome") or item.get("name")
                cor = item.get("cor")
            elif isinstance(item, (tuple, list)):
                nome = item[0] if item else ""
                cor = item[1] if len(item) > 1 else None
            else:
                nome, cor = item, None
            nome = _clean_name(nome)
            key = nome.casefold()
            if not nome or key in used:
                continue
            used.add(key)
            self._insert_etapa(funil_id, nome, ordem, cor, "ativo", stamp)
            ordem += 1
        for nome, cor in DEFAULT_EXIT_STAGES:
            key = nome.casefold()
            if key in used:
                continue
            used.add(key)
            self._insert_etapa(funil_id, nome, ordem, cor, "saida", stamp)
            ordem += 1

    def _insert_etapa(
        self,
        funil_id: int,
        nome: str,
        ordem: int,
        cor: str | None,
        tipo: str,
        stamp: str,
    ) -> int:
        cursor = self._conn.execute(
            "INSERT INTO etapas (funil_id, nome, ordem, cor, tipo, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (int(funil_id), nome, int(ordem), cor, tipo, stamp),
        )
        return int(cursor.lastrowid)

    # ---------------------------------------------------------------- etapas
    def list_etapas(
        self, funil_id: int, incluir_saida: bool = True
    ) -> list[dict]:
        sql = (
            "SELECT id, funil_id, nome, ordem, cor, tipo, criado_em "
            "FROM etapas WHERE funil_id=?"
        )
        params: list = [int(funil_id)]
        if not incluir_saida:
            sql += " AND tipo='ativo'"
        sql += (
            " ORDER BY CASE tipo WHEN 'ativo' THEN 0 ELSE 1 END, ordem, id"
        )
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql, params).fetchall()]

    def get_etapa(self, etapa_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, funil_id, nome, ordem, cor, tipo, criado_em "
                "FROM etapas WHERE id=?",
                (int(etapa_id),),
            ).fetchone()
        return dict(row) if row else None

    def first_active_stage(self, funil_id: int) -> dict | None:
        stages = self.list_etapas(funil_id, incluir_saida=False)
        return stages[0] if stages else None

    def create_etapa(
        self,
        funil_id: int,
        nome: str,
        tipo: str = "ativo",
        cor: str | None = None,
    ) -> int:
        nome = _clean_name(nome)
        if not nome:
            raise ValueError("Informe um nome para a etapa.")
        if tipo not in ("ativo", "saida"):
            raise ValueError("Tipo de etapa inválido.")
        stamp = now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(ordem), -1) AS max_ordem FROM etapas "
                "WHERE funil_id=? AND tipo=?",
                (int(funil_id), tipo),
            ).fetchone()
            ordem = int(row["max_ordem"] or -1) + 1
            etapa_id = self._insert_etapa(
                funil_id, nome, ordem, cor, tipo, stamp
            )
            self._conn.commit()
            return etapa_id

    def rename_etapa(
        self,
        etapa_id: int,
        nome: str | None = None,
        cor: str | None = None,
    ) -> bool:
        fields = []
        params: list = []
        if nome is not None:
            clean = _clean_name(nome)
            if not clean:
                raise ValueError("Informe um nome para a etapa.")
            fields.append("nome=?")
            params.append(clean)
        if cor is not None:
            fields.append("cor=?")
            params.append(cor)
        if not fields:
            return False
        params.append(int(etapa_id))
        with self._lock:
            cursor = self._conn.execute(
                f"UPDATE etapas SET {', '.join(fields)} WHERE id=?", params
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def reorder_etapas(self, funil_id: int, ordered_ids: list[int]) -> None:
        with self._lock:
            for ordem, etapa_id in enumerate(ordered_ids):
                self._conn.execute(
                    "UPDATE etapas SET ordem=? WHERE id=? AND funil_id=?",
                    (ordem, int(etapa_id), int(funil_id)),
                )
            self._conn.commit()

    def delete_etapa(self, etapa_id: int, destino_id: int) -> int:
        """Exclui uma etapa movendo os leads para ``destino_id``."""
        if int(etapa_id) == int(destino_id):
            raise ValueError("Escolha uma etapa de destino diferente.")
        stamp = now_iso()
        with self._lock:
            origem = self.get_etapa(etapa_id)
            destino = self.get_etapa(destino_id)
            if origem is None or destino is None:
                raise ValueError("Etapa não encontrada.")
            if int(origem["funil_id"]) != int(destino["funil_id"]):
                raise ValueError("As etapas precisam ser do mesmo funil.")
            funil_id = int(origem["funil_id"])
            rows = self._conn.execute(
                "SELECT lead_hash FROM lead_funil WHERE funil_id=? AND etapa_id=?",
                (funil_id, int(etapa_id)),
            ).fetchall()
            for row in rows:
                lead_hash = str(row["lead_hash"])
                self._conn.execute(
                    "UPDATE lead_funil SET etapa_id=?, atualizado_em=? "
                    "WHERE lead_hash=? AND funil_id=?",
                    (int(destino_id), stamp, lead_hash, funil_id),
                )
                self._record_event(
                    lead_hash,
                    funil_id,
                    "etapa",
                    origem["nome"],
                    destino["nome"],
                    "Etapa excluída; lead movido automaticamente.",
                    stamp,
                )
            self._conn.execute("DELETE FROM etapas WHERE id=?", (int(etapa_id),))
            self._conn.commit()
            return len(rows)

    # ---------------------------------------------------------------- cards
    def add_lead(
        self,
        lead_hash: str,
        funil_id: int,
        etapa_id: int | None = None,
        pacote: str | None = None,
        proximo_followup: str | None = None,
    ) -> bool:
        lead_hash = str(lead_hash or "").strip()
        if not lead_hash:
            raise ValueError("Lead inválido.")
        with self._lock:
            if etapa_id is None:
                stage = self.first_active_stage(funil_id)
                if stage is None:
                    raise ValueError("O funil não possui etapas ativas.")
                etapa_id = int(stage["id"])
            stage = self.get_etapa(etapa_id)
            if stage is None or int(stage["funil_id"]) != int(funil_id):
                raise ValueError("Etapa inválida para este funil.")
            exists = self._conn.execute(
                "SELECT 1 FROM leads WHERE hash=?", (lead_hash,)
            ).fetchone()
            if exists is None:
                raise ValueError("Lead não encontrado na base.")
            stamp = now_iso()
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO lead_funil "
                "(lead_hash, funil_id, etapa_id, pacote, proximo_followup, "
                "anotacoes, ultimo_contato_em, arquivado_em, criado_em, "
                "atualizado_em) VALUES (?, ?, ?, ?, ?, '', NULL, NULL, ?, ?)",
                (
                    lead_hash,
                    int(funil_id),
                    int(etapa_id),
                    pacote,
                    proximo_followup,
                    stamp,
                    stamp,
                ),
            )
            inserted = cursor.rowcount > 0
            if inserted:
                self._record_event(
                    lead_hash,
                    funil_id,
                    "importacao",
                    None,
                    stage["nome"],
                    None,
                    stamp,
                )
            self._conn.commit()
            return inserted

    def import_candidates(
        self,
        funil_id: int,
        cidade: str | None = None,
        min_score: float | None = None,
        min_nota: float | None = None,
        busca: str | None = None,
        limite: int | None = None,
    ) -> list[dict]:
        where, params = self._candidate_filters(
            funil_id, cidade, min_score, busca, min_nota
        )
        sql = (
            "SELECT l.hash, l.nome, l.cidade, l.nota, l.aval, l.tel, "
            "l.wpp_numero, l.score, l.grupo_id "
            "FROM leads l "
            "LEFT JOIN lead_funil lf ON lf.lead_hash=l.hash "
            "AND lf.funil_id=? "
            f"WHERE {where} "
            "ORDER BY COALESCE(l.score, 0) DESC, l.nome COLLATE NOCASE"
        )
        if limite is not None:
            sql += " LIMIT ?"
            params.append(int(limite))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def count_import_candidates(
        self,
        funil_id: int,
        cidade: str | None = None,
        min_score: float | None = None,
        min_nota: float | None = None,
        busca: str | None = None,
    ) -> int:
        where, params = self._candidate_filters(
            funil_id, cidade, min_score, busca, min_nota
        )
        sql = (
            "SELECT COUNT(*) AS n FROM leads l "
            "LEFT JOIN lead_funil lf ON lf.lead_hash=l.hash "
            "AND lf.funil_id=? "
            f"WHERE {where}"
        )
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return int(row["n"] or 0) if row else 0

    def _candidate_filters(
        self,
        funil_id: int,
        cidade: str | None,
        min_score: float | None,
        busca: str | None,
        min_nota: float | None = None,
    ) -> tuple[str, list]:
        where = ["lf.lead_hash IS NULL"]
        params: list = [int(funil_id)]
        if cidade:
            where.append("l.cidade = ? COLLATE NOCASE")
            params.append(_clean_name(cidade))
        if min_score is not None:
            where.append("COALESCE(l.score, 0) >= ?")
            params.append(float(min_score))
        if min_nota is not None:
            where.append("COALESCE(l.nota, 0) >= ?")
            params.append(float(min_nota))
        if busca:
            term = f"%{_clean_name(busca)}%"
            where.append(
                "(l.nome LIKE ? OR l.cidade LIKE ? OR l.tel LIKE ?)"
            )
            params.extend([term, term, term])
        return " AND ".join(where), params

    def import_leads(
        self,
        funil_id: int,
        lead_hashes: list[str] | None = None,
        etapa_id: int | None = None,
        cidade: str | None = None,
        min_score: float | None = None,
        min_nota: float | None = None,
        busca: str | None = None,
    ) -> int:
        with self._lock:
            if etapa_id is None:
                stage = self.first_active_stage(funil_id)
                if stage is None:
                    raise ValueError("O funil não possui etapas ativas.")
                etapa_id = int(stage["id"])
            stage = self.get_etapa(etapa_id)
            if stage is None or int(stage["funil_id"]) != int(funil_id):
                raise ValueError("Etapa inválida para este funil.")
            if lead_hashes is None:
                lead_hashes = [
                    str(item["hash"])
                    for item in self.import_candidates(
                        funil_id,
                        cidade=cidade,
                        min_score=min_score,
                        min_nota=min_nota,
                        busca=busca,
                    )
                ]
            stamp = now_iso()
            inserted = 0
            for lead_hash in lead_hashes:
                cursor = self._conn.execute(
                    "INSERT OR IGNORE INTO lead_funil "
                    "(lead_hash, funil_id, etapa_id, pacote, "
                    "proximo_followup, anotacoes, ultimo_contato_em, "
                    "arquivado_em, criado_em, atualizado_em) "
                    "VALUES (?, ?, ?, NULL, NULL, '', NULL, NULL, ?, ?)",
                    (
                        str(lead_hash),
                        int(funil_id),
                        int(etapa_id),
                        stamp,
                        stamp,
                    ),
                )
                if cursor.rowcount > 0:
                    inserted += 1
                    self._record_event(
                        str(lead_hash),
                        funil_id,
                        "importacao",
                        None,
                        stage["nome"],
                        None,
                        stamp,
                    )
            self._conn.commit()
            return inserted

    def _card_filters(
        self,
        funil_id: int,
        busca: str | None = None,
        cidade: str | None = None,
        min_nota: float | None = None,
        followup_hoje: bool = False,
        sem_contato_dias: int | None = None,
        incluir_arquivados: bool = False,
    ) -> tuple[str, list]:
        where = ["lf.funil_id=?"]
        params: list = [int(funil_id)]
        if not incluir_arquivados:
            where.append("lf.arquivado_em IS NULL")
        if busca:
            term = f"%{_clean_name(busca)}%"
            where.append(
                "(l.nome LIKE ? OR l.cidade LIKE ? OR l.tel LIKE ?)"
            )
            params.extend([term, term, term])
        if cidade:
            where.append("l.cidade = ? COLLATE NOCASE")
            params.append(_clean_name(cidade))
        if min_nota is not None:
            where.append("COALESCE(l.nota, 0) >= ?")
            params.append(float(min_nota))
        if followup_hoje:
            where.append(
                "lf.proximo_followup IS NOT NULL "
                "AND lf.proximo_followup <> '' "
                "AND lf.proximo_followup <= ?"
            )
            params.append(today_iso())
        if sem_contato_dias is not None:
            cutoff = (
                datetime.now(timezone.utc)
                - timedelta(days=max(int(sem_contato_dias), 0))
            ).isoformat(timespec="seconds")
            where.append(
                "(lf.ultimo_contato_em IS NULL OR lf.ultimo_contato_em <= ?)"
            )
            params.append(cutoff)
        return " AND ".join(where), params

    def _card_select(self) -> str:
        return (
            "SELECT lf.lead_hash, lf.funil_id, lf.etapa_id, lf.pacote, "
            "lf.proximo_followup, lf.anotacoes, lf.ultimo_contato_em, "
            "lf.arquivado_em, lf.criado_em, lf.atualizado_em, "
            "l.nome, l.cidade, l.endereco, l.nota, l.aval, l.tel, "
            "l.wpp_numero, l.site, l.site_dominio, l.grupo_id, l.score, "
            "l.data_json, e.nome AS etapa_nome, e.tipo AS etapa_tipo, "
            "e.cor AS etapa_cor, "
            # Subconsulta correlacionada: aproveita o índice de `grupo_id` e
            # evita agregar a tabela `leads` inteira em cada card/etapa.
            "CASE WHEN l.grupo_id IS NOT NULL AND TRIM(l.grupo_id) <> '' "
            "  THEN (SELECT COUNT(*) FROM leads l2 WHERE l2.grupo_id = l.grupo_id) "
            "  ELSE 0 END AS grupo_total "
            "FROM lead_funil lf "
            "JOIN leads l ON l.hash=lf.lead_hash "
            "JOIN etapas e ON e.id=lf.etapa_id "
        )

    def list_cards(
        self,
        funil_id: int,
        etapa_id: int,
        limit: int = 50,
        offset: int = 0,
        **filters,
    ) -> list[dict]:
        where, params = self._card_filters(funil_id, **filters)
        where += " AND lf.etapa_id=?"
        params.append(int(etapa_id))
        sql = (
            self._card_select()
            + f"WHERE {where} "
            "ORDER BY lf.atualizado_em DESC, l.nome COLLATE NOCASE "
            "LIMIT ? OFFSET ?"
        )
        params.extend([max(int(limit), 0), max(int(offset), 0)])
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._card_from_row(row) for row in rows]

    def get_card(self, lead_hash: str, funil_id: int) -> dict | None:
        sql = self._card_select() + "WHERE lf.lead_hash=? AND lf.funil_id=?"
        with self._lock:
            row = self._conn.execute(
                sql, (str(lead_hash), int(funil_id))
            ).fetchone()
        return self._card_from_row(row) if row else None

    @staticmethod
    def _card_from_row(row) -> dict:
        try:
            data = json.loads(row["data_json"] or "{}")
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        card = dict(data)
        for key in row.keys():
            if key == "data_json":
                continue
            card[key] = row[key]
        card["hash"] = str(row["lead_hash"])
        card.setdefault("pacote", None)
        card.setdefault("anotacoes", "")
        card.setdefault("grupo_total", 0)
        return card

    def counts_by_stage(self, funil_id: int, **filters) -> list[dict]:
        where, params = self._card_filters(funil_id, **filters)
        sql = (
            "SELECT lf.etapa_id, COUNT(*) AS total "
            "FROM lead_funil lf "
            "JOIN leads l ON l.hash=lf.lead_hash "
            f"WHERE {where} "
            "GROUP BY lf.etapa_id"
        )
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        counts = {int(row["etapa_id"]): int(row["total"]) for row in rows}
        stages = self.list_etapas(funil_id)
        for stage in stages:
            stage["total"] = counts.get(int(stage["id"]), 0)
        return stages

    def board_page(
        self,
        funil_id: int,
        limits: dict[int, int] | None = None,
        default_limit: int = 25,
        incluir_saida: bool = True,
        **filters,
    ) -> dict:
        """Etapas + contagens + cards em uma única captura do lock."""
        limits = {int(k): int(v) for k, v in (limits or {}).items()}
        with self._lock:
            stages = self.list_etapas(funil_id, incluir_saida=incluir_saida)
            where, params = self._card_filters(funil_id, **filters)
            rows = self._conn.execute(
                "SELECT lf.etapa_id, COUNT(*) AS total "
                "FROM lead_funil lf JOIN leads l ON l.hash=lf.lead_hash "
                f"WHERE {where} GROUP BY lf.etapa_id",
                params,
            ).fetchall()
            counts = {int(row["etapa_id"]): int(row["total"]) for row in rows}
            for stage in stages:
                stage["total"] = counts.get(int(stage["id"]), 0)
            cards: dict[int, list[dict]] = {}
            for stage in stages:
                stage_id = int(stage["id"])
                limit = max(int(limits.get(stage_id, default_limit)), 0)
                card_where, card_params = self._card_filters(funil_id, **filters)
                card_where += " AND lf.etapa_id=?"
                card_params.append(stage_id)
                sql = (
                    self._card_select()
                    + f"WHERE {card_where} "
                    "ORDER BY lf.atualizado_em DESC, l.nome COLLATE NOCASE "
                    "LIMIT ? OFFSET ?"
                )
                card_params.extend([limit, 0])
                rows = self._conn.execute(sql, card_params).fetchall()
                cards[stage_id] = [self._card_from_row(row) for row in rows]
        return {"funil_id": int(funil_id), "etapas": stages, "cards": cards}

    def board(
        self,
        funil_id: int,
        limite_por_etapa: int = 50,
        incluir_saida: bool = True,
        **filters,
    ) -> dict:
        data = self.board_page(
            funil_id,
            default_limit=limite_por_etapa,
            incluir_saida=incluir_saida,
            **filters,
        )
        return {"funil_id": data["funil_id"], "etapas": data["etapas"], "cards": data["cards"]}

    def list_lead_cidades(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT TRIM(cidade) AS cidade FROM leads "
                "WHERE TRIM(COALESCE(cidade, '')) <> '' "
                "ORDER BY cidade COLLATE NOCASE"
            ).fetchall()
        return [row["cidade"] for row in rows]

    # ---------------------------------------------------------------- eventos
    def _record_event(
        self,
        lead_hash: str,
        funil_id: int | None,
        tipo: str,
        de: str | None = None,
        para: str | None = None,
        nota: str | None = None,
        stamp: str | None = None,
    ) -> None:
        self._conn.execute(
            "INSERT INTO eventos (lead_hash, funil_id, tipo, de, para, nota, "
            "criado_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                str(lead_hash),
                int(funil_id) if funil_id is not None else None,
                tipo,
                de,
                para,
                nota,
                stamp or now_iso(),
            ),
        )

    def record_event(
        self,
        lead_hash: str,
        funil_id: int | None,
        tipo: str,
        de: str | None = None,
        para: str | None = None,
        nota: str | None = None,
    ) -> None:
        with self._lock:
            self._record_event(lead_hash, funil_id, tipo, de, para, nota)
            self._conn.commit()

    def timeline(
        self, lead_hash: str, funil_id: int | None = None, limit: int = 200
    ) -> list[dict]:
        sql = (
            "SELECT id, lead_hash, funil_id, tipo, de, para, nota, criado_em "
            "FROM eventos WHERE lead_hash=?"
        )
        params: list = [str(lead_hash)]
        if funil_id is not None:
            sql += " AND (funil_id=? OR funil_id IS NULL)"
            params.append(int(funil_id))
        sql += " ORDER BY criado_em DESC, id DESC LIMIT ?"
        params.append(max(int(limit), 1))
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql, params).fetchall()]

    # ---------------------------------------------------------------- mover
    def _move_locked(
        self,
        lead_hash: str,
        funil_id: int,
        etapa_id: int,
        nota: str | None,
        stamp: str,
    ) -> dict | None:
        row = self._conn.execute(
            "SELECT lf.etapa_id, e.nome AS etapa_nome "
            "FROM lead_funil lf JOIN etapas e ON e.id=lf.etapa_id "
            "WHERE lf.lead_hash=? AND lf.funil_id=?",
            (str(lead_hash), int(funil_id)),
        ).fetchone()
        if row is None:
            raise ValueError("Lead não está neste funil.")
        destino = self.get_etapa(etapa_id)
        if destino is None or int(destino["funil_id"]) != int(funil_id):
            raise ValueError("Etapa de destino inválida.")
        if int(row["etapa_id"]) == int(etapa_id):
            return None
        self._conn.execute(
            "UPDATE lead_funil SET etapa_id=?, atualizado_em=? "
            "WHERE lead_hash=? AND funil_id=?",
            (int(etapa_id), stamp, str(lead_hash), int(funil_id)),
        )
        self._record_event(
            lead_hash,
            funil_id,
            "etapa",
            row["etapa_nome"],
            destino["nome"],
            nota,
            stamp,
        )
        return {
            "from_etapa_id": int(row["etapa_id"]),
            "from_etapa_nome": row["etapa_nome"],
            "to_etapa_id": int(destino["id"]),
            "to_etapa_nome": destino["nome"],
        }

    def move_lead(
        self,
        lead_hash: str,
        funil_id: int,
        etapa_id: int,
        nota: str | None = None,
    ) -> dict | None:
        stamp = now_iso()
        with self._lock:
            moved = self._move_locked(
                lead_hash, funil_id, etapa_id, nota, stamp
            )
            self._conn.commit()
            return moved

    def move_leads(
        self,
        funil_id: int,
        lead_hashes: list[str],
        etapa_id: int,
        nota: str | None = None,
    ) -> dict:
        stamp = now_iso()
        moved = 0
        origins: dict[str, int] = {}
        with self._lock:
            for lead_hash in lead_hashes:
                result = self._move_locked(lead_hash, funil_id, etapa_id, nota, stamp)
                if result:
                    moved += 1
                    origins[str(lead_hash)] = int(result["from_etapa_id"])
            self._conn.commit()
        return {"moved": moved, "origins": origins}

    # ---------------------------------------------------------------- campos
    def registrar_contato(
        self,
        lead_hash: str,
        funil_id: int,
        nota: str | None = None,
        mover_para_etapa_id: int | None = None,
    ) -> dict:
        """Registra o contato mesmo sem mudar de etapa (requisito do card)."""
        stamp = now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT ultimo_contato_em FROM lead_funil WHERE lead_hash=? AND funil_id=?",
                (str(lead_hash), int(funil_id)),
            ).fetchone()
            if row is None:
                raise ValueError("Lead não está neste funil.")
            previous_contato = row["ultimo_contato_em"]
            self._conn.execute(
                "UPDATE lead_funil SET ultimo_contato_em=?, atualizado_em=? "
                "WHERE lead_hash=? AND funil_id=?",
                (stamp, stamp, str(lead_hash), int(funil_id)),
            )
            move = None
            if mover_para_etapa_id is not None:
                move = self._move_locked(
                    lead_hash,
                    funil_id,
                    int(mover_para_etapa_id),
                    nota or "Contato registrado; lead avançou automaticamente.",
                    stamp,
                )
            self._record_event(
                lead_hash,
                funil_id,
                "contato",
                None,
                None,
                nota or "Telefone copiado",
                stamp,
            )
            self._conn.commit()
            return {
                "ok": True,
                "moved": bool(move),
                "previous_contato": previous_contato,
                "new_contato": stamp,
                "from_etapa_id": (move or {}).get("from_etapa_id"),
                "to_etapa_id": (move or {}).get("to_etapa_id"),
            }

    def undo_last_contact(self, lead_hash: str, funil_id: int) -> dict | None:
        """Desfaz o último contato (e o movimento automático, se houve)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id, de, para, criado_em FROM eventos "
                "WHERE lead_hash=? AND funil_id=? AND tipo='contato' "
                "ORDER BY criado_em DESC, id DESC LIMIT 1",
                (str(lead_hash), int(funil_id)),
            ).fetchone()
            if row is None:
                return None
            contact_id = int(row["id"])
            stamp = str(row["criado_em"])
            prev = self._conn.execute(
                "SELECT criado_em FROM eventos "
                "WHERE lead_hash=? AND funil_id=? AND tipo='contato' AND id < ? "
                "ORDER BY criado_em DESC, id DESC LIMIT 1",
                (str(lead_hash), int(funil_id), contact_id),
            ).fetchone()
            previous_contato = prev["criado_em"] if prev else None
            moved = self._conn.execute(
                "SELECT de, para FROM eventos "
                "WHERE lead_hash=? AND funil_id=? AND tipo='etapa' AND criado_em=? "
                "ORDER BY id DESC LIMIT 1",
                (str(lead_hash), int(funil_id), stamp),
            ).fetchone()
            from_etapa_id = None
            to_etapa_id = None
            if moved and str(moved["de"] or "") != str(moved["para"] or ""):
                from_stage = self._conn.execute(
                    "SELECT id FROM etapas WHERE funil_id=? AND nome=? LIMIT 1",
                    (int(funil_id), str(moved["de"])),
                ).fetchone()
                to_stage = self._conn.execute(
                    "SELECT id FROM etapas WHERE funil_id=? AND nome=? LIMIT 1",
                    (int(funil_id), str(moved["para"])),
                ).fetchone()
                if from_stage and to_stage:
                    from_etapa_id = int(from_stage["id"])
                    to_etapa_id = int(to_stage["id"])
                    self._conn.execute(
                        "UPDATE lead_funil SET etapa_id=? WHERE lead_hash=? AND funil_id=? AND etapa_id=?",
                        (from_etapa_id, str(lead_hash), int(funil_id), to_etapa_id),
                    )
                    self._conn.execute(
                        "DELETE FROM eventos WHERE lead_hash=? AND funil_id=? AND tipo='etapa' AND criado_em=?",
                        (str(lead_hash), int(funil_id), stamp),
                    )
            self._conn.execute(
                "UPDATE lead_funil SET ultimo_contato_em=?, atualizado_em=? "
                "WHERE lead_hash=? AND funil_id=?",
                (previous_contato, now_iso(), str(lead_hash), int(funil_id)),
            )
            self._conn.execute("DELETE FROM eventos WHERE id=?", (contact_id,))
            self._record_event(
                lead_hash, funil_id, "nota", None, None,
                "Contato desfeito pelo usuário", now_iso(),
            )
            self._conn.commit()
            return {
                "ok": True,
                "restored_contato": previous_contato,
                "from_etapa_id": to_etapa_id,
                "to_etapa_id": from_etapa_id,
            }

    def set_notas(self, lead_hash: str, funil_id: int, anotacoes: str) -> bool:
        text = str(anotacoes or "")
        with self._lock:
            row = self._conn.execute(
                "SELECT anotacoes FROM lead_funil WHERE lead_hash=? AND funil_id=?",
                (str(lead_hash), int(funil_id)),
            ).fetchone()
            if row is None:
                raise ValueError("Lead não está neste funil.")
            if (row["anotacoes"] or "") == text:
                return False
            stamp = now_iso()
            self._conn.execute(
                "UPDATE lead_funil SET anotacoes=?, atualizado_em=? "
                "WHERE lead_hash=? AND funil_id=?",
                (text, stamp, str(lead_hash), int(funil_id)),
            )
            self._record_event(
                lead_hash, funil_id, "nota", None, None, text, stamp
            )
            self._conn.commit()
            return True

    def set_followup(
        self,
        lead_hash: str,
        funil_id: int,
        proximo_followup: str | None,
    ) -> bool:
        value = str(proximo_followup or "").strip() or None
        with self._lock:
            row = self._conn.execute(
                "SELECT proximo_followup FROM lead_funil "
                "WHERE lead_hash=? AND funil_id=?",
                (str(lead_hash), int(funil_id)),
            ).fetchone()
            if row is None:
                raise ValueError("Lead não está neste funil.")
            if (row["proximo_followup"] or None) == value:
                return False
            stamp = now_iso()
            self._conn.execute(
                "UPDATE lead_funil SET proximo_followup=?, atualizado_em=? "
                "WHERE lead_hash=? AND funil_id=?",
                (value, stamp, str(lead_hash), int(funil_id)),
            )
            self._record_event(
                lead_hash,
                funil_id,
                "followup",
                None,
                None,
                value or "Follow-up removido",
                stamp,
            )
            self._conn.commit()
            return True

    def set_pacote(
        self, lead_hash: str, funil_id: int, pacote: str | None
    ) -> bool:
        value = str(pacote or "").strip() or None
        with self._lock:
            row = self._conn.execute(
                "SELECT pacote FROM lead_funil WHERE lead_hash=? AND funil_id=?",
                (str(lead_hash), int(funil_id)),
            ).fetchone()
            if row is None:
                raise ValueError("Lead não está neste funil.")
            if (row["pacote"] or None) == value:
                return False
            self._conn.execute(
                "UPDATE lead_funil SET pacote=?, atualizado_em=? "
                "WHERE lead_hash=? AND funil_id=?",
                (value, now_iso(), str(lead_hash), int(funil_id)),
            )
            self._conn.commit()
            return True

    def archive_lead(
        self, lead_hash: str, funil_id: int, archived: bool = True
    ) -> bool:
        stamp = now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM lead_funil WHERE lead_hash=? AND funil_id=?",
                (str(lead_hash), int(funil_id)),
            ).fetchone()
            if row is None:
                return False
            self._conn.execute(
                "UPDATE lead_funil SET arquivado_em=?, atualizado_em=? "
                "WHERE lead_hash=? AND funil_id=?",
                (stamp if archived else None, stamp, str(lead_hash), int(funil_id)),
            )
            self._record_event(
                lead_hash,
                funil_id,
                "arquivamento",
                None,
                None,
                "Arquivado" if archived else "Restaurado",
                stamp,
            )
            self._conn.commit()
            return True

    def archive_leads(
        self, funil_id: int, lead_hashes: list[str], archived: bool = True
    ) -> int:
        changed = 0
        for lead_hash in lead_hashes:
            if self.archive_lead(lead_hash, funil_id, archived):
                changed += 1
        return changed

    def list_archived(self, funil_id: int, limit: int = 200) -> list[dict]:
        """Cards arquivados do funil, mais recentes primeiro."""
        sql = (
            self._card_select()
            + "WHERE lf.funil_id=? AND lf.arquivado_em IS NOT NULL "
            "ORDER BY lf.arquivado_em DESC, l.nome COLLATE NOCASE LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(
                sql, (int(funil_id), max(int(limit), 1))
            ).fetchall()
        return [self._card_from_row(row) for row in rows]

    # ---------------------------------------------------------------- grupos
    def group_units(self, lead_hash: str, funil_id: int | None = None) -> list[dict]:
        with self._lock:
            row = self._conn.execute(
                "SELECT grupo_id FROM leads WHERE hash=?", (str(lead_hash),)
            ).fetchone()
            group_id = str(row["grupo_id"] or "").strip() if row else ""
            if not group_id:
                return []
            sql = (
                "SELECT l.hash, l.nome, l.cidade, l.nota, l.tel, "
                "l.grupo_id, e.nome AS etapa_nome "
                "FROM leads l "
            )
            params: list = [group_id, str(lead_hash)]
            if funil_id is not None:
                sql += (
                    "LEFT JOIN lead_funil lf ON lf.lead_hash=l.hash "
                    "AND lf.funil_id=? "
                    "LEFT JOIN etapas e ON e.id=lf.etapa_id "
                )
                params = [int(funil_id), group_id, str(lead_hash)]
            sql += "WHERE l.grupo_id=? AND l.hash<>? ORDER BY l.nome COLLATE NOCASE"
            rows = self._conn.execute(sql, params).fetchall()
        result = []
        for item in rows:
            data = dict(item)
            data["etapa_nome"] = data.get("etapa_nome") or "Fora do funil"
            result.append(data)
        return result

    def backfill_grupos(self) -> int:
        with self._lock:
            return backfill_grupo_ids(self._conn)

    # ---------------------------------------------------------------- modelos
    def list_modelos(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, nome, corpo, criado_em, atualizado_em "
                "FROM mensagem_modelos ORDER BY nome COLLATE NOCASE"
            ).fetchall()
        return [dict(row) for row in rows]

    def create_modelo(self, nome: str, corpo: str) -> int:
        nome = _clean_name(nome)
        if not nome:
            raise ValueError("Informe um nome para o modelo.")
        stamp = now_iso()
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO mensagem_modelos "
                "(nome, corpo, criado_em, atualizado_em) VALUES (?, ?, ?, ?)",
                (nome, str(corpo or ""), stamp, stamp),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def update_modelo(
        self, modelo_id: int, nome: str | None = None, corpo: str | None = None
    ) -> bool:
        fields = []
        params: list = []
        if nome is not None:
            clean = _clean_name(nome)
            if not clean:
                raise ValueError("Informe um nome para o modelo.")
            fields.append("nome=?")
            params.append(clean)
        if corpo is not None:
            fields.append("corpo=?")
            params.append(str(corpo))
        if not fields:
            return False
        fields.append("atualizado_em=?")
        params.append(now_iso())
        params.append(int(modelo_id))
        with self._lock:
            cursor = self._conn.execute(
                f"UPDATE mensagem_modelos SET {', '.join(fields)} WHERE id=?",
                params,
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def delete_modelo(self, modelo_id: int) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM mensagem_modelos WHERE id=?", (int(modelo_id),)
            )
            self._conn.commit()
            return cursor.rowcount > 0
