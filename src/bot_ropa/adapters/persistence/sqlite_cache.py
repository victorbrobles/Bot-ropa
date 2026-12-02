"""Caché de respuestas de la IA: misma pregunta, misma respuesta, sin volver a pagar."""

from __future__ import annotations

import json
import time
from pathlib import Path

from .db import Database, as_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_cache (
    key         TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    created_at  DOUBLE PRECISION NOT NULL
)
"""


class SqliteCache:
    def __init__(self, db: Database | str | Path, clock=time.time):
        self._db = as_db(db)
        self._clock = clock
        self._db.script(SCHEMA)

    def get(self, key: str, max_age: float) -> dict | None:
        row = self._db.fetchone("SELECT data, created_at FROM ai_cache WHERE key = ?", (key,))
        if not row or self._clock() - row["created_at"] > max_age:
            return None
        return json.loads(row["data"])

    def set(self, key: str, data: dict) -> None:
        self._db.execute(
            "INSERT INTO ai_cache (key, data, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT (key) DO UPDATE SET data = excluded.data, created_at = excluded.created_at",
            (key, json.dumps(data, ensure_ascii=False), self._clock()))
