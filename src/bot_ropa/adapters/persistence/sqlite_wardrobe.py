"""Repositorio del armario (SQLite en local, Postgres/Supabase en producción)."""

from __future__ import annotations

import json
from pathlib import Path

from ...domain.wardrobe import GarmentDetails, WardrobeItem
from .db import Database, as_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS wardrobe_items (
    id          TEXT PRIMARY KEY,
    owner_id    TEXT NOT NULL,
    details     TEXT NOT NULL,
    photos      TEXT NOT NULL DEFAULT '[]',
    source      TEXT NOT NULL,
    confidence  DOUBLE PRECISION,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wardrobe_owner ON wardrobe_items(owner_id, created_at);
CREATE TABLE IF NOT EXISTS favorite_items (
    owner_id    TEXT NOT NULL,
    item_id     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (owner_id, item_id)
)
"""
SELECT = ("SELECT w.*, CASE WHEN f.item_id IS NULL THEN 0 ELSE 1 END AS favorite FROM wardrobe_items w "
          "LEFT JOIN favorite_items f ON f.item_id = w.id AND f.owner_id = w.owner_id ")


class SqliteWardrobeRepository:
    def __init__(self, db: Database | str | Path):
        self._db = as_db(db)
        self._db.script(SCHEMA)

    def add(self, item: WardrobeItem) -> None:
        self._db.execute(
            "INSERT INTO wardrobe_items (id, owner_id, details, photos, source, confidence, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (item.id, item.owner_id, json.dumps(item.details.to_dict(), ensure_ascii=False),
             json.dumps(item.photos), item.source, item.confidence, item.created_at, item.updated_at))

    def update(self, item: WardrobeItem) -> None:
        self._db.execute(
            "UPDATE wardrobe_items SET details = ?, photos = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
            (json.dumps(item.details.to_dict(), ensure_ascii=False), json.dumps(item.photos),
             item.updated_at, item.id, item.owner_id))

    def get(self, owner_id: str, item_id: str) -> WardrobeItem | None:
        row = self._db.fetchone(SELECT + "WHERE w.id = ? AND w.owner_id = ?", (item_id, owner_id))
        return _row_to_item(row) if row else None

    def list(self, owner_id: str) -> list[WardrobeItem]:
        rows = self._db.fetchall(SELECT + "WHERE w.owner_id = ? ORDER BY w.created_at DESC", (owner_id,))
        return [_row_to_item(r) for r in rows]

    def set_favorite(self, owner_id: str, item_id: str, favorite: bool, now: str) -> None:
        if favorite:
            self._db.execute("INSERT INTO favorite_items (owner_id, item_id, created_at) VALUES (?, ?, ?) "
                             "ON CONFLICT DO NOTHING", (owner_id, item_id, now))
        else:
            self._db.execute("DELETE FROM favorite_items WHERE owner_id = ? AND item_id = ?", (owner_id, item_id))

    def delete(self, owner_id: str, item_id: str) -> bool:
        self._db.execute("DELETE FROM favorite_items WHERE owner_id = ? AND item_id = ?", (owner_id, item_id))
        return self._db.execute("DELETE FROM wardrobe_items WHERE id = ? AND owner_id = ?", (item_id, owner_id)) > 0


def _row_to_item(row: dict) -> WardrobeItem:
    return WardrobeItem(
        id=row["id"], owner_id=row["owner_id"],
        details=GarmentDetails.from_dict(json.loads(row["details"])),
        photos=json.loads(row["photos"]), source=row["source"], confidence=row["confidence"],
        created_at=row["created_at"], updated_at=row["updated_at"], favorite=bool(row.get("favorite")),
    )
