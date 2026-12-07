"""Usuarios y sesiones (SQLite en local, Postgres/Supabase en producción)."""

from __future__ import annotations

from pathlib import Path

from ...domain.accounts import User
from .db import Database, as_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id             TEXT PRIMARY KEY,
    email          TEXT NOT NULL UNIQUE,
    name           TEXT NOT NULL,
    password_hash  TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    expires_at  DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)
"""

# Tablas con datos de cada usuario (columna owner_id)
OWNED_TABLES = ("wardrobe_items", "favorite_items", "saved_outfits", "chosen_outfits")


class SqliteUserRepository:
    def __init__(self, db: Database | str | Path):
        self._db = as_db(db)
        self._db.script(SCHEMA)

    def count(self) -> int:
        return int(self._db.fetchone("SELECT COUNT(*) AS n FROM users")["n"])

    def add(self, user: User, password_hash: str) -> None:
        self._db.execute("INSERT INTO users (id, email, name, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                         (user.id, user.email, user.name, password_hash, user.created_at))

    def by_email(self, email: str) -> tuple[User, str] | None:
        row = self._db.fetchone("SELECT * FROM users WHERE email = ?", (email,))
        return (_user(row), row["password_hash"]) if row else None

    def by_id(self, user_id: str) -> User | None:
        row = self._db.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
        return _user(row) if row else None

    def add_session(self, token_hash: str, user_id: str, expires_at: float) -> None:
        self._db.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                         (token_hash, user_id, expires_at))

    def session_user(self, token_hash: str, now: float) -> str | None:
        row = self._db.fetchone("SELECT user_id, expires_at FROM sessions WHERE token_hash = ?", (token_hash,))
        if not row:
            return None
        if row["expires_at"] < now:
            self.delete_session(token_hash)
            return None
        return row["user_id"]

    def delete_session(self, token_hash: str) -> None:
        self._db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def claim_existing_data(self, user_id: str) -> dict:
        """Asigna al usuario todo lo creado antes de que existieran las cuentas."""
        moved = {}
        for table in OWNED_TABLES:
            if self._table_exists(table):
                moved[table] = self._db.execute(f"UPDATE {table} SET owner_id = ? WHERE owner_id <> ?", (user_id, user_id))
        if self._table_exists("style_profiles"):
            # Un único perfil por usuario: nos quedamos con el último que se modificó.
            latest = self._db.fetchone("SELECT owner_id FROM style_profiles ORDER BY updated_at DESC LIMIT 1")
            if latest:
                self._db.execute("DELETE FROM style_profiles WHERE owner_id <> ?", (latest["owner_id"],))
                self._db.execute("UPDATE style_profiles SET owner_id = ? WHERE owner_id = ?", (user_id, latest["owner_id"]))
                moved["style_profiles"] = 1
        return moved

    def _table_exists(self, table: str) -> bool:
        if self._db.is_postgres:
            row = self._db.fetchone("SELECT to_regclass(?) AS t", (table,))
            return bool(row and row["t"])
        return bool(self._db.fetchone("SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)))


def _user(row: dict) -> User:
    return User(row["id"], row["email"], row["name"], row["created_at"])
