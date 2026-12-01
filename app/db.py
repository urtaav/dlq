"""Persistencia de la cola e historial en SQLite (sin servidor aparte)."""

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    url          TEXT NOT NULL,
    platform     TEXT NOT NULL,
    mode         TEXT NOT NULL CHECK (mode IN ('video', 'audio')),
    quality      TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',
    progress     REAL NOT NULL DEFAULT 0,
    speed        REAL,
    eta          INTEGER,
    title        TEXT,
    thumbnail    TEXT,
    uploader     TEXT,
    duration     REAL,
    files        TEXT NOT NULL DEFAULT '[]',
    size         INTEGER,
    error        TEXT,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL,
    completed_at REAL
);
CREATE INDEX IF NOT EXISTS idx_items_status ON items(status, id);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Campos que puede tocar el worker; evita armar SQL con nombres arbitrarios.
UPDATABLE = {"status", "progress", "speed", "eta", "title", "thumbnail", "uploader",
             "duration", "files", "size", "error", "completed_at"}
ACTIVE = ("pending", "downloading", "processing")


class Repo:
    def __init__(self, path: Path):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            # Si el contenedor se apagó a media descarga, esa tarea vuelve a la cola.
            self._conn.execute(
                "UPDATE items SET status='pending', progress=0, speed=NULL, eta=NULL "
                "WHERE status IN ('downloading', 'processing')"
            )
            self._conn.commit()

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["files"] = json.loads(item["files"])
        return item

    def all_items(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM items ORDER BY id DESC LIMIT 500").fetchall()
        return [self._row(r) for r in rows]

    def get(self, item_id: int) -> dict[str, Any] | None:
        with self._lock:
            return self._row(self._conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone())

    def is_queued(self, url: str, mode: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                f"SELECT 1 FROM items WHERE url=? AND mode=? AND status IN ({','.join('?' * len(ACTIVE))})",
                (url, mode, *ACTIVE),
            ).fetchone()
        return row is not None

    def add(self, url: str, platform: str, mode: str, quality: str) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO items (url, platform, mode, quality, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (url, platform, mode, quality, now, now),
            )
            self._conn.commit()
            item_id = cur.lastrowid
        return self.get(item_id)

    def update(self, item_id: int, **fields: Any) -> dict[str, Any] | None:
        unknown = set(fields) - UPDATABLE
        if unknown:
            raise ValueError(f"Campos no permitidos: {unknown}")
        if "files" in fields:
            fields["files"] = json.dumps(fields["files"])
        fields["updated_at"] = time.time()
        sets = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._conn.execute(f"UPDATE items SET {sets} WHERE id=?", (*fields.values(), item_id))
            self._conn.commit()
        return self.get(item_id)

    def next_pending(self) -> dict[str, Any] | None:
        with self._lock:
            return self._row(self._conn.execute(
                "SELECT * FROM items WHERE status='pending' ORDER BY id LIMIT 1").fetchone())

    def has_pending(self) -> bool:
        with self._lock:
            return self._conn.execute("SELECT 1 FROM items WHERE status='pending' LIMIT 1").fetchone() is not None

    def delete(self, item_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM items WHERE id=?", (item_id,))
            self._conn.commit()

    def delete_where_status(self, *statuses: str) -> list[int]:
        marks = ",".join("?" * len(statuses))
        with self._lock:
            ids = [r[0] for r in self._conn.execute(f"SELECT id FROM items WHERE status IN ({marks})", statuses)]
            self._conn.execute(f"DELETE FROM items WHERE status IN ({marks})", statuses)
            self._conn.commit()
        return ids

    def ids_where_status(self, *statuses: str) -> list[int]:
        marks = ",".join("?" * len(statuses))
        with self._lock:
            return [r[0] for r in self._conn.execute(f"SELECT id FROM items WHERE status IN ({marks})", statuses)]

    def get_settings(self, defaults: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM settings").fetchall()
        stored = {r["key"]: json.loads(r["value"]) for r in rows}
        return {**defaults, **{k: v for k, v in stored.items() if k in defaults}}

    def save_settings(self, values: dict[str, Any]) -> None:
        with self._lock:
            self._conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                [(k, json.dumps(v)) for k, v in values.items()],
            )
            self._conn.commit()
