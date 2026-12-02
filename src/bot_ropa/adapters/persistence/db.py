"""Acceso a la base de datos: SQLite (en tu PC) o Postgres (Supabase en producción).

Los repositorios escriben SQL estándar con «?» como marcador y esta capa lo
adapta a cada motor. Se elige con DATABASE_URL: si empieza por postgres:// se
usa Postgres; si no, un fichero SQLite (DATABASE_PATH).
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path


class Database:
    def __init__(self, url: str):
        self.is_postgres = url.startswith(("postgres://", "postgresql://"))
        if self.is_postgres:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            # prepare_threshold=None: compatible con los «poolers» de Supabase.
            self._pool = ConnectionPool(url, min_size=1, max_size=5, open=True, timeout=20,
                                        kwargs={"row_factory": dict_row, "autocommit": True, "prepare_threshold": None})
        else:
            if url != ":memory:":
                Path(url).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(url, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._lock = threading.Lock()

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_postgres else sql

    def execute(self, sql: str, params: tuple = ()) -> int:
        """Ejecuta y devuelve las filas afectadas."""
        if self.is_postgres:
            with self._pool.connection() as conn:
                return conn.execute(self._sql(sql), params).rowcount
        with self._lock, self._conn:
            return self._conn.execute(sql, params).rowcount

    def fetchone(self, sql: str, params: tuple = ()) -> dict | None:
        if self.is_postgres:
            with self._pool.connection() as conn:
                return conn.execute(self._sql(sql), params).fetchone()
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def fetchall(self, sql: str, params: tuple = ()) -> list[dict]:
        if self.is_postgres:
            with self._pool.connection() as conn:
                return conn.execute(self._sql(sql), params).fetchall()
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def script(self, schema: str) -> None:
        for statement in schema.split(";"):
            if statement.strip():
                self.execute(statement)

    def close(self) -> None:
        if self.is_postgres:
            self._pool.close()
        else:
            self._conn.close()


def as_db(target: "Database | str | Path") -> Database:
    return target if isinstance(target, Database) else Database(str(target))
