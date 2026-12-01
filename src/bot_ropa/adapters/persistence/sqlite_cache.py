"""Caché de respuestas de la IA en SQLite: misma pregunta, misma respuesta, sin volver a pagar."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_cache (
    key         TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    created_at  REAL NOT NULL
);
"""


class SqliteCache:
    def __init__(self, path: str | Path, clock=time.time):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        self._clock = clock
        with self._lock, self._conn:
            self._conn.executescript(SCHEMA)

    def get(self, key: str, max_age: float) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT data, created_at FROM ai_cache WHERE key = ?", (key,)).fetchone()
        if not row or self._clock() - row[1] > max_age:
            return None
        return json.loads(row[0])

    def set(self, key: str, data: dict) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO ai_cache VALUES (?, ?, ?)",
                               (key, json.dumps(data, ensure_ascii=False), self._clock()))
