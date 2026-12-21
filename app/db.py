"""Database access: one small psycopg pool, read helpers, and tx() for audited writes."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from app import config

_pool: ConnectionPool | None = None


class DatabaseUnavailable(RuntimeError):
    """No DATABASE_URL, or the database cannot be reached."""


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        url = config.database_url()
        if not url:
            raise DatabaseUnavailable("Brak DATABASE_URL: uzupełnij plik .env albo zmienne w Render.")
        _pool = ConnectionPool(
            url,
            min_size=1,
            max_size=4,
            max_idle=300,
            kwargs={"row_factory": dict_row, "autocommit": True, "connect_timeout": 10},
            check=ConnectionPool.check_connection,
            name="remonty",
            open=True,
        )
    return _pool


def close() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def connection() -> Iterator[psycopg.Connection[Any]]:
    try:
        with pool().connection(timeout=15) as conn:
            yield conn
    except (PoolTimeout, psycopg.OperationalError) as e:
        raise DatabaseUnavailable(str(e)) from e


def rows(sql: str, params: tuple | dict | None = None) -> list[dict[str, Any]]:
    with connection() as conn:
        return conn.execute(sql, params).fetchall()


def row(sql: str, params: tuple | dict | None = None) -> dict[str, Any] | None:
    with connection() as conn:
        return conn.execute(sql, params).fetchone()


@contextmanager
def tx(actor: str, reason: str) -> Iterator[psycopg.Connection[Any]]:
    """One transaction whose first statement names who acts and why, for the audit trigger."""
    with connection() as conn, conn.transaction():
        conn.execute(
            "SELECT set_config('app.actor', %s, true), set_config('app.reason', %s, true)",
            (actor, reason),
        )
        yield conn


def ping() -> str:
    """For /health: 'ok', 'not configured' or 'unavailable'."""
    if not config.database_url():
        return "not configured"
    try:
        row("SELECT 1 AS ok")
        return "ok"
    except DatabaseUnavailable:
        return "unavailable"
