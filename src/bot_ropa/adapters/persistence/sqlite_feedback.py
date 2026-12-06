"""Outfits elegidos y sus valoraciones."""

from __future__ import annotations

import json
from pathlib import Path

from ...domain.feedback import ChosenOutfit, Feedback
from .db import Database, as_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS chosen_outfits (
    id          TEXT PRIMARY KEY,
    owner_id    TEXT NOT NULL,
    item_ids    TEXT NOT NULL,
    context     TEXT NOT NULL,
    chosen_at   DOUBLE PRECISION NOT NULL,
    status      TEXT NOT NULL,
    feedback    TEXT
);
CREATE INDEX IF NOT EXISTS idx_chosen_owner ON chosen_outfits(owner_id, chosen_at)
"""


class SqliteFeedbackRepository:
    def __init__(self, db: Database | str | Path):
        self._db = as_db(db)
        self._db.script(SCHEMA)

    def add(self, o: ChosenOutfit) -> None:
        self._db.execute(
            "INSERT INTO chosen_outfits (id, owner_id, item_ids, context, chosen_at, status, feedback) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (o.id, o.owner_id, json.dumps(o.item_ids), json.dumps(o.context, ensure_ascii=False), o.chosen_at,
             o.status, _fb(o.feedback)))

    def update(self, o: ChosenOutfit) -> None:
        self._db.execute("UPDATE chosen_outfits SET status = ?, feedback = ? WHERE id = ? AND owner_id = ?",
                         (o.status, _fb(o.feedback), o.id, o.owner_id))

    def get(self, owner_id: str, outfit_id: str) -> ChosenOutfit | None:
        row = self._db.fetchone("SELECT * FROM chosen_outfits WHERE id = ? AND owner_id = ?", (outfit_id, owner_id))
        return _row(row) if row else None

    def recent(self, owner_id: str, limit: int = 30) -> list[ChosenOutfit]:
        rows = self._db.fetchall(
            "SELECT * FROM chosen_outfits WHERE owner_id = ? ORDER BY chosen_at DESC LIMIT ?", (owner_id, limit))
        return [_row(r) for r in rows]


def _fb(f: Feedback | None) -> str | None:
    if f is None:
        return None
    return json.dumps({"rating": f.rating, "combination": f.combination, "thermal": f.thermal,
                       "disliked_items": list(f.disliked_items), "comment": f.comment}, ensure_ascii=False)


def _row(r: dict) -> ChosenOutfit:
    fb = json.loads(r["feedback"]) if r["feedback"] else None
    return ChosenOutfit(
        id=r["id"], owner_id=r["owner_id"], item_ids=json.loads(r["item_ids"]), context=json.loads(r["context"]),
        chosen_at=float(r["chosen_at"]), status=r["status"],
        feedback=Feedback(fb["rating"], fb["combination"], fb["thermal"], tuple(fb["disliked_items"]), fb["comment"])
        if fb else None)
