"""Conexão e esquema SQLite do LEAD HUNTER (biblioteca padrão, sem ORM)."""

import sqlite3
from pathlib import Path

from app.data.migrations import SCHEMA_VERSION, migrate

SCHEMA = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS places_raw (
  place_id    TEXT PRIMARY KEY,
  url         TEXT,
  nome        TEXT,
  lat REAL, lng REAL,
  nota REAL, aval INTEGER,
  categoria   TEXT,
  card_text   TEXT,
  first_seen  TEXT, last_seen TEXT
);

CREATE TABLE IF NOT EXISTS leads (
  hash        TEXT PRIMARY KEY,
  place_id    TEXT UNIQUE,
  nome TEXT, cidade TEXT, endereco TEXT,
  nota REAL, aval INTEGER, categoria TEXT, nivel_preco INTEGER,
  tel TEXT, tel_tipo TEXT, wpp_numero TEXT, wpp_status TEXT, wpp_fonte TEXT,
  site TEXT, site_dominio TEXT, url TEXT,
  score REAL, grupo_id TEXT,
  status TEXT DEFAULT 'novo',
  created_at TEXT, last_seen TEXT, last_detail_at TEXT,
  data_json   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS idx_leads_cidade ON leads(cidade);
CREATE INDEX IF NOT EXISTS idx_leads_score  ON leads(score DESC);
CREATE INDEX IF NOT EXISTS idx_leads_grupo  ON leads(grupo_id);

CREATE TABLE IF NOT EXISTS captures (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT, finished_at TEXT,
  params_json TEXT, stats_json TEXT, stopped INTEGER
);

CREATE TABLE IF NOT EXISTS cell_runs (
  capture_id INTEGER, term TEXT, cell_key TEXT,
  n_cards INTEGER, n_new INTEGER, exhausted INTEGER, capped INTEGER, error TEXT,
  PRIMARY KEY (capture_id, term, cell_key)
);

CREATE TABLE IF NOT EXISTS empty_cells (
  cell_key TEXT PRIMARY KEY,
  capture_id INTEGER,
  term TEXT,
  created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_empty_cells_created ON empty_cells(created_at);

CREATE TABLE IF NOT EXISTS outreach (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_hash TEXT, channel TEXT, pacote TEXT, sent_at TEXT, resultado TEXT, obs TEXT
);
"""


def connect(db_path: Path | str) -> sqlite3.Connection:
    """Abre (ou cria) o banco, ativa WAL e aplica as migrações versionadas."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.exists() and path.stat().st_size > 0
    conn = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    migrate(conn, path, SCHEMA, existed=existed)
    conn.commit()
    return conn
