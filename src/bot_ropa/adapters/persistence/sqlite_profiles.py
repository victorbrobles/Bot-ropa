"""Perfiles de estilo (una fila por usuario)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ...domain.explore import StyleProfile
from .db import Database, as_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS style_profiles (
    owner_id    TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    updated_at  TEXT NOT NULL
)
"""


class SqliteProfileRepository:
    def __init__(self, db: Database | str | Path):
        self._db = as_db(db)
        self._db.script(SCHEMA)

    def get(self, owner_id: str) -> StyleProfile:
        row = self._db.fetchone("SELECT data FROM style_profiles WHERE owner_id = ?", (owner_id,))
        return StyleProfile.from_dict(json.loads(row["data"])) if row else StyleProfile()

    def save(self, owner_id: str, profile: StyleProfile) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._db.execute(
            "INSERT INTO style_profiles (owner_id, data, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT (owner_id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
            (owner_id, json.dumps(profile.to_dict(), ensure_ascii=False), now))
