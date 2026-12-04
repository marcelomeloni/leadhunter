import sqlite3

from app.data.db import connect
from app.data.migrations import SCHEMA_VERSION


def _tables(conn):
    return {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }


def test_new_database_has_crm_tables_and_version(tmp_path):
    db_path = tmp_path / "leads.db"
    conn = connect(db_path)

    assert {
        "funis",
        "etapas",
        "lead_funil",
        "eventos",
        "mensagem_modelos",
    } <= _tables(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION

    funil = conn.execute("SELECT id, nome FROM funis").fetchone()
    assert funil["nome"] == "Meu funil"
    etapas = conn.execute(
        "SELECT nome, tipo FROM etapas WHERE funil_id=? ORDER BY ordem",
        (funil["id"],),
    ).fetchall()
    assert [row["nome"] for row in etapas[:5]] == [
        "Novo",
        "Contatado",
        "Respondeu",
        "Proposta",
        "Fechado",
    ]
    assert [row["tipo"] for row in etapas[-3:]] == ["saida", "saida", "saida"]
    conn.close()

    # Nenhum backup é criado em banco novo.
    assert not list(tmp_path.glob("*.bak-*"))


def test_legacy_database_is_backed_up_and_migrated(tmp_path):
    db_path = tmp_path / "leads.db"
    legacy = sqlite3.connect(db_path)
    legacy.executescript(
        """
        CREATE TABLE leads (
          hash TEXT PRIMARY KEY,
          place_id TEXT UNIQUE,
          nome TEXT, cidade TEXT, endereco TEXT,
          nota REAL, aval INTEGER, categoria TEXT, nivel_preco INTEGER,
          tel TEXT, tel_tipo TEXT, wpp_numero TEXT, wpp_status TEXT,
          wpp_fonte TEXT, site TEXT, site_dominio TEXT, url TEXT,
          score REAL, grupo_id TEXT, status TEXT DEFAULT 'novo',
          created_at TEXT, last_seen TEXT, last_detail_at TEXT,
          data_json TEXT NOT NULL
        );
        """
    )
    legacy.execute(
        "INSERT INTO leads (hash, nome, tel, data_json) VALUES (?, ?, ?, ?)",
        ("a", "Pousada A", "+5512987654321", "{}"),
    )
    legacy.commit()
    legacy.close()

    conn = connect(db_path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert {"funis", "etapas", "lead_funil", "eventos"} <= _tables(conn)
    assert conn.execute("SELECT COUNT(*) AS n FROM leads").fetchone()["n"] == 1
    conn.close()

    backups = list(tmp_path.glob("leads.db.bak-*"))
    assert len(backups) == 1
    # O backup preserva o estado anterior (sem tabelas do CRM).
    backup = sqlite3.connect(backups[0])
    backup.row_factory = sqlite3.Row
    assert "funis" not in {
        row["name"]
        for row in backup.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    backup.close()


def test_backfill_groups_by_shared_phone(tmp_path):
    db_path = tmp_path / "leads.db"
    legacy = sqlite3.connect(db_path)
    legacy.executescript(
        """
        CREATE TABLE leads (
          hash TEXT PRIMARY KEY, place_id TEXT UNIQUE,
          nome TEXT, cidade TEXT, endereco TEXT,
          nota REAL, aval INTEGER, categoria TEXT, nivel_preco INTEGER,
          tel TEXT, tel_tipo TEXT, wpp_numero TEXT, wpp_status TEXT,
          wpp_fonte TEXT, site TEXT, site_dominio TEXT, url TEXT,
          score REAL, grupo_id TEXT, status TEXT DEFAULT 'novo',
          created_at TEXT, last_seen TEXT, last_detail_at TEXT,
          data_json TEXT NOT NULL
        );
        """
    )
    rows = [
        ("a", "Unidade A", "+5512987654321"),
        ("b", "Unidade B", "(12) 98765-4321"),
        ("c", "Sozinho", "+5511999999999"),
    ]
    for lead_hash, nome, tel in rows:
        legacy.execute(
            "INSERT INTO leads (hash, nome, tel, data_json) VALUES (?, ?, ?, ?)",
            (lead_hash, nome, tel, "{}"),
        )
    legacy.commit()
    legacy.close()

    conn = connect(db_path)
    groups = {
        row["hash"]: row["grupo_id"]
        for row in conn.execute("SELECT hash, grupo_id FROM leads").fetchall()
    }
    assert groups["a"]
    assert groups["a"] == groups["b"]
    assert groups["c"] is None
    conn.close()


def test_reconnect_does_not_create_more_backups(tmp_path):
    db_path = tmp_path / "leads.db"
    connect(db_path).close()
    connect(db_path).close()
    assert not list(tmp_path.glob("*.bak-*"))
