"""Persistencia en SQLite.

Una sola base de datos guarda la bitácora de eventos (solo se agrega), el
estado proyectado de la experiencia, los cambios aplicados, los rechazos, los
resultados analíticos, la retroalimentación y el registro de auditoría.

Todas las consultas son parametrizadas (nunca se concatena texto en el SQL).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Bitácora: cada evento aceptado, se haya aplicado o no.
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    received_at TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    trace TEXT NOT NULL,
    raw TEXT NOT NULL,
    applied INTEGER NOT NULL,
    state_version INTEGER NOT NULL,
    note TEXT,
    UNIQUE (source, source_record_id)
);
CREATE INDEX IF NOT EXISTS idx_events_occurred ON events (occurred_at);

CREATE TABLE IF NOT EXISTS rejected_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    stage TEXT NOT NULL,
    reason TEXT NOT NULL,
    raw TEXT NOT NULL,
    received_at TEXT NOT NULL,
    ingested_at TEXT NOT NULL
);

-- Estado proyectado de la experiencia ---------------------------------
CREATE TABLE IF NOT EXISTS state_meta (
    experience_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    updated_at TEXT,
    last_event_id TEXT
);
CREATE TABLE IF NOT EXISTS enrollments (
    student_id TEXT PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    event_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS participation (
    student_id TEXT PRIMARY KEY,
    views INTEGER NOT NULL DEFAULT 0,
    posts INTEGER NOT NULL DEFAULT 0,
    last_activity_at TEXT,
    last_event_id TEXT
);
CREATE TABLE IF NOT EXISTS submissions (
    student_id TEXT NOT NULL,
    activity_id TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    on_time INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    event_id TEXT NOT NULL,
    PRIMARY KEY (student_id, activity_id)
);
CREATE TABLE IF NOT EXISTS grades (
    student_id TEXT NOT NULL,
    activity_id TEXT NOT NULL,
    grade REAL NOT NULL,
    occurred_at TEXT NOT NULL,
    event_id TEXT NOT NULL,
    PRIMARY KEY (student_id, activity_id)
);
CREATE TABLE IF NOT EXISTS resources (
    resource_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    activity_id TEXT,
    occurred_at TEXT NOT NULL,
    event_id TEXT NOT NULL
);

-- Trazabilidad de las actualizaciones -----------------------------------
CREATE TABLE IF NOT EXISTS state_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    changed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_changes_event ON state_changes (event_id);

-- Analítica y retroalimentación ------------------------------------------
CREATE TABLE IF NOT EXISTS prediction_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_version TEXT NOT NULL,
    state_version INTEGER NOT NULL,
    as_of TEXT NOT NULL,
    created_at TEXT NOT NULL,
    features TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS predictions (
    run_id INTEGER NOT NULL,
    student_id TEXT NOT NULL,
    probability REAL NOT NULL,
    level TEXT NOT NULL,
    feature_values TEXT NOT NULL,
    factors TEXT NOT NULL,
    PRIMARY KEY (run_id, student_id)
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    audience TEXT NOT NULL,
    student_id TEXT,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    rationale TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS interventions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    note TEXT,
    registered_by TEXT NOT NULL,
    sim_time TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    role TEXT NOT NULL,
    operation TEXT NOT NULL,
    allowed INTEGER NOT NULL,
    detail TEXT
);
"""


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)


def loads(text: str | None) -> Any:
    return None if text is None else json.loads(text)


class Database:
    """Envoltura mínima sobre sqlite3."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False: Streamlit puede atender reruns desde hilos distintos.
        # isolation_level=None: las transacciones se controlan explícitamente.
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def reset(self) -> None:
        """Elimina todas las tablas y vuelve a crear el esquema vacío."""
        tables = [
            r["name"]
            for r in self.query("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
        ]
        for name in tables:
            self.conn.execute(f'DROP TABLE IF EXISTS "{name}"')  # nombres leídos del propio esquema
        self.conn.executescript(SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Cursor]:
        cur = self.conn.cursor()
        try:
            cur.execute("BEGIN")
            yield cur
            cur.execute("COMMIT")
        except Exception:
            cur.execute("ROLLBACK")
            raise
        finally:
            cur.close()

    def query(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def execute(self, sql: str, params: tuple | dict = ()) -> int:
        with self.transaction() as cur:
            cur.execute(sql, params)
            return int(cur.lastrowid or 0)

    # --- configuración ---------------------------------------------------
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.query_one("SELECT value FROM settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
