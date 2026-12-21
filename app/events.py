"""Events and the demo clock (APP_SPEC 6.1, 8.2). Every write pairs with one app.zdarzenie row.

"Now" is the demo date from app.ustawienia (zegar_demo) with the current Warsaw time of day.
The demo seed backdates its history with `at(when)`, which makes the app's own services read that time.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

DEMO_NOW_SQL = """
    SELECT COALESCE((SELECT wartosc::date FROM app.ustawienia WHERE klucz = 'zegar_demo'),
                    (now() AT TIME ZONE 'Europe/Warsaw')::date)
           + (now() AT TIME ZONE 'Europe/Warsaw')::time(0) AS teraz
"""

CZLOWIEK = "czlowiek"
AI = "ai"


_FROZEN: ContextVar[datetime | None] = ContextVar("demo_now_frozen", default=None)


@contextmanager
def at(when: datetime) -> Iterator[None]:
    """Run app code as if the demo clock read `when` (only the demo seed does this)."""
    token = _FROZEN.set(when)
    try:
        yield
    finally:
        _FROZEN.reset(token)


def demo_now(conn: psycopg.Connection[Any]) -> datetime:
    frozen = _FROZEN.get()
    if frozen is not None:
        return frozen
    return conn.execute(DEMO_NOW_SQL).fetchone()["teraz"]


def demo_today(conn: psycopg.Connection[Any]) -> date:
    return demo_now(conn).date()


def setting(conn: psycopg.Connection[Any], key: str, default: str = "") -> str:
    found = conn.execute("SELECT wartosc FROM app.ustawienia WHERE klucz = %s", (key,)).fetchone()
    return found["wartosc"] if found else default


def log_event(
    conn: psycopg.Connection[Any],
    projekt_id: int | None,
    typ: str,
    aktor: str,
    *,
    krok: int | str | None = None,
    dane: dict[str, Any] | None = None,
    zrodlo: str = CZLOWIEK,
    czas: datetime | None = None,
) -> int:
    """Insert one event. `projekt_id` is None outside a project (e.g. dane_podglad); `krok` is the
    krok_projektu id; `zrodlo` is 'czlowiek' or 'ai'."""
    found = conn.execute(
        "INSERT INTO app.zdarzenie (projekt_id, typ, krok, aktor, dane, czas) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (projekt_id, typ, None if krok is None else str(krok), aktor,
         Jsonb({"zrodlo": zrodlo, **(dane or {})}), czas or demo_now(conn)),
    ).fetchone()
    return found["id"]
