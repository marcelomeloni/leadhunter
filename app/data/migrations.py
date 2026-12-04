"""Migrações versionadas do SQLite do LEAD HUNTER.

O esquema base (``leads``, ``places_raw`` etc.) é criado de forma idempotente.
As tabelas do CRM de negociação entram na versão 2 e são criadas com
``IF NOT EXISTS``; o ``PRAGMA user_version`` registra a versão aplicada.
Antes de sair de uma versão antiga, uma cópia consistente do banco é gravada
ao lado do original com o sufixo ``.bak-AAAAMMDD-HHMMSS``.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 2

DEFAULT_FUNNEL_NAME = "Meu funil"

# (nome, cor) das etapas ativas e de saída do funil padrão. Também são usadas
# por funis novos criados na interface.
DEFAULT_ACTIVE_STAGES = (
    ("Novo", "#6B7280"),
    ("Contatado", "#2563EB"),
    ("Respondeu", "#7C3AED"),
    ("Proposta", "#D97706"),
    ("Fechado", "#059669"),
)
DEFAULT_EXIT_STAGES = (
    ("Sem interesse", "#DC2626"),
    ("Número inválido", "#9CA3AF"),
    ("Não perturbe", "#B45309"),
)

CRM_SCHEMA = """
CREATE TABLE IF NOT EXISTS funis (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nome TEXT NOT NULL,
  criado_em TEXT NOT NULL,
  arquivado_em TEXT
);

CREATE TABLE IF NOT EXISTS etapas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  funil_id INTEGER NOT NULL REFERENCES funis(id) ON DELETE CASCADE,
  nome TEXT NOT NULL,
  ordem INTEGER NOT NULL,
  cor TEXT,
  tipo TEXT NOT NULL DEFAULT 'ativo',
  criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_etapas_funil ON etapas(funil_id, ordem);

CREATE TABLE IF NOT EXISTS lead_funil (
  lead_hash TEXT NOT NULL REFERENCES leads(hash) ON DELETE CASCADE,
  funil_id INTEGER NOT NULL REFERENCES funis(id) ON DELETE CASCADE,
  etapa_id INTEGER NOT NULL REFERENCES etapas(id) ON DELETE RESTRICT,
  pacote TEXT,
  proximo_followup TEXT,
  anotacoes TEXT NOT NULL DEFAULT '',
  ultimo_contato_em TEXT,
  arquivado_em TEXT,
  criado_em TEXT NOT NULL,
  atualizado_em TEXT NOT NULL,
  PRIMARY KEY (lead_hash, funil_id)
);
CREATE INDEX IF NOT EXISTS idx_lead_funil_board
  ON lead_funil(funil_id, etapa_id, atualizado_em);
CREATE INDEX IF NOT EXISTS idx_lead_funil_followup
  ON lead_funil(funil_id, proximo_followup);

CREATE TABLE IF NOT EXISTS eventos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_hash TEXT NOT NULL REFERENCES leads(hash) ON DELETE CASCADE,
  funil_id INTEGER REFERENCES funis(id) ON DELETE SET NULL,
  tipo TEXT NOT NULL,
  de TEXT,
  para TEXT,
  nota TEXT,
  criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_eventos_lead ON eventos(lead_hash, criado_em DESC);

CREATE TABLE IF NOT EXISTS mensagem_modelos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nome TEXT NOT NULL,
  corpo TEXT NOT NULL,
  criado_em TEXT NOT NULL,
  atualizado_em TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _backup_database(conn: sqlite3.Connection, db_path: Path) -> Path | None:
    """Copia o banco de forma consistente (inclui conteúdo do WAL)."""
    source = Path(db_path)
    if not source.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = source.with_name(f"{source.name}.bak-{stamp}")
    counter = 1
    while target.exists():
        target = source.with_name(f"{source.name}.bak-{stamp}-{counter}")
        counter += 1
    destination = sqlite3.connect(str(target))
    try:
        conn.backup(destination)
    finally:
        destination.close()
    return target


def _insert_etapa(
    conn: sqlite3.Connection,
    funil_id: int,
    nome: str,
    ordem: int,
    cor: str | None,
    tipo: str,
    stamp: str,
) -> int:
    cursor = conn.execute(
        "INSERT INTO etapas (funil_id, nome, ordem, cor, tipo, criado_em) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (int(funil_id), nome, int(ordem), cor, tipo, stamp),
    )
    return int(cursor.lastrowid)


def seed_default_funnel(conn: sqlite3.Connection) -> int | None:
    """Cria o funil padrão apenas quando ainda não existe nenhum funil."""
    row = conn.execute("SELECT COUNT(*) AS n FROM funis").fetchone()
    if row is not None and int(row["n"] or 0) > 0:
        return None
    stamp = now_iso()
    cursor = conn.execute(
        "INSERT INTO funis (nome, criado_em) VALUES (?, ?)",
        (DEFAULT_FUNNEL_NAME, stamp),
    )
    funil_id = int(cursor.lastrowid)
    ordem = 0
    for nome, cor in DEFAULT_ACTIVE_STAGES:
        _insert_etapa(conn, funil_id, nome, ordem, cor, "ativo", stamp)
        ordem += 1
    for nome, cor in DEFAULT_EXIT_STAGES:
        _insert_etapa(conn, funil_id, nome, ordem, cor, "saida", stamp)
        ordem += 1
    return funil_id


def migrate(
    conn: sqlite3.Connection,
    db_path: Path | str,
    base_schema: str,
    *,
    target_version: int = SCHEMA_VERSION,
    existed: bool = True,
) -> int:
    """Aplica o esquema base e as migrações até ``target_version``.

    Retorna a versão que estava gravada antes da chamada. O backup só é feito
    quando o arquivo já existia e a versão é anterior à atual; bancos novos não
    geram arquivos de backup desnecessários.
    """
    current = int(conn.execute("PRAGMA user_version").fetchone()[0] or 0)
    if current < target_version and existed:
        _backup_database(conn, Path(db_path))

    conn.executescript(base_schema)
    conn.executescript(CRM_SCHEMA)
    seed_default_funnel(conn)

    if current < target_version:
        # A versão 2 introduz o CRM. Bancos legados estão na versão 0; não há
        # versão 1 intermediária publicada, então o mesmo script cobre ambos.
        from app.data.crm_repo import backfill_grupo_ids

        backfill_grupo_ids(conn)
        conn.execute(f"PRAGMA user_version = {int(target_version)}")
    conn.commit()
    return current
