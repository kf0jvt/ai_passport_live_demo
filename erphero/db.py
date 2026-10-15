"""Connection handling, row helpers and schema creation.

All SQL lives in the repositories (and the seed); this module only provides plumbing.
"""
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from erphero.config import settings

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def connect(path: Path | str | None = None, shared_across_threads: bool = False) -> sqlite3.Connection:
    """Open a new connection. Each thread (e.g. an agent run) should open its own.

    LangChain executes tools on a worker pool, so an agent run's connection must opt in to being
    used from those threads; it is still owned by exactly one run.
    """
    conn = sqlite3.connect(str(path or settings.db_path), timeout=30,
                           check_same_thread=not shared_across_threads)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text())


def get_db() -> sqlite3.Connection:
    """Per-request connection for Flask routes, closed automatically at teardown."""
    from flask import g

    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None) -> None:
    from flask import g

    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app) -> None:
    app.teardown_appcontext(close_db)


# --- Row helpers: repositories return plain dicts so they serialise to JSON easily ---

def query_all(conn: sqlite3.Connection, sql: str, params=()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def query_one(conn: sqlite3.Connection, sql: str, params=()) -> dict | None:
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def execute(conn: sqlite3.Connection, sql: str, params=()) -> int:
    """Run a write statement, commit, and return the new row id."""
    cur = conn.execute(sql, params)
    conn.commit()
    return cur.lastrowid


def next_number(conn: sqlite3.Connection, table: str, column: str, prefix: str, width: int = 4) -> str:
    """Next sequential record number, e.g. next_number(conn, 'invoices', 'invoice_number', 'INV')."""
    rows = conn.execute(f"SELECT {column} FROM {table} WHERE {column} LIKE ?", (prefix + "%",)).fetchall()
    highest = 0
    for (value,) in rows:
        match = re.fullmatch(re.escape(prefix) + r"(\d+)", value)
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}{highest + 1:0{width}d}"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
