"""Build the demo database (APP_SPEC 11 and 12).

    python -m db.seed --reset              # demo-safe: stored AI answers only, the simulated mailbox
    python -m db.seed --reset --na-zywo    # AI_MODE from the environment and real Gmail

Drops and rebuilds the schemas crm, app and audit in one transaction, so a failure leaves the
previous data in place. Opcje → Resetuj demo will call reset_demo() (Phase 3).

It loads the synthetic CRM (db/crm_data.py) before the audit triggers exist, so the bulk load
is not logged row by row; then the settings and the three users. The AI cache survives the
rebuild, and demo/ai_cache.json (if present) refills it on a fresh database.

Resetuj demo leaves the app demo-safe, so a presenter cannot forget: tryb_ai = cache_only (no live
AI call; a missing answer shows the plain template) and tryb_poczty = demo (no Gmail; Wyślij is
recorded, Sprawdź skrzynkę receives the demo offers from local files). Opcje switches both back.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import json

import psycopg
from psycopg.types.json import Jsonb

from app import auth, config, db
from db import crm_data, demo_projects

SQL_DIR = Path(__file__).resolve().parent
ACTOR = "seed"
REASON = "Resetuj demo"
AI_CACHE_FILE = config.ROOT / "demo" / "ai_cache.json"
# Order matters: the CRM loads before audit.sql, which attaches triggers to every existing table.
CRM_SCHEMA = "schema_crm.sql"
APP_SCHEMAS = ("schema_app.sql", "schema_poc.sql")
LAST_SCHEMAS = ("audit.sql", "roles.sql")

DEMO_CLOCK = date(2027, 5, 17)   # "today" in the demo; Opcje can move it
INACTIVITY_DAYS = 5              # APP_SPEC 5.6 default
DEMO_PASSWORD = "123"            # APP_SPEC 3; the only password the repository may hold
DEMO_SAFE_AI = "cache_only"      # after Resetuj demo: stored AI answers only
DEMO_SAFE_MAIL = "demo"          # after Resetuj demo: the simulated mailbox (app/mail.py)

# crm.administrator: property administrators, invented names. Bolek and Lolek are also app users.
ADMINISTRATORS = (
    (1, "Bolek", "Mazur", "bolek", "+48 501 100 201"),
    (2, "Lolek", "Kowal", "lolek", "+48 501 100 202"),
    (3, "Teresa", "Wilk", "twilk", "+48 501 100 203"),
)

# app.uzytkownik (APP_SPEC 3): equal rights; Bolek and Lolek link to their crm.administrator rows.
USERS = (
    ("admin", "Administrator Systemu", None),
    ("bolek", "Bolek Mazur", 1),
    ("lolek", "Lolek Kowal", 2),
)

Log = Callable[[str], None]


class SeedError(RuntimeError):
    """The seed cannot run; the message says how to fix it."""


def _sql(conn: psycopg.Connection[Any], name: str) -> None:
    conn.execute((SQL_DIR / name).read_text(encoding="utf-8"))  # no parameters: % stays literal


def _save_ai_cache(conn: psycopg.Connection[Any]) -> list[dict[str, Any]]:
    if conn.execute("SELECT to_regclass('app.ai_cache') AS t").fetchone()["t"] is None:
        return []
    return conn.execute("SELECT klucz, akcja, wynik, model, utworzono FROM app.ai_cache").fetchall()


def _restore_ai_cache(conn: psycopg.Connection[Any], saved: list[dict[str, Any]]) -> None:
    rows = list(saved)
    if AI_CACHE_FILE.is_file():
        rows += json.loads(AI_CACHE_FILE.read_text(encoding="utf-8"))
    for r in rows:
        conn.execute(
            "INSERT INTO app.ai_cache (klucz, akcja, wynik, model, utworzono) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (klucz) DO NOTHING",
            (r["klucz"], r["akcja"], Jsonb(r["wynik"]), r["model"], r["utworzono"]),
        )


def _crm(conn: psycopg.Connection[Any]) -> None:
    rows = crm_data.build_crm(config.plus_address)
    with conn.cursor() as cur:
        for table in crm_data.INSERT_ORDER:
            with cur.copy(f"COPY crm.{table} ({crm_data.COLUMNS[table]}) FROM STDIN") as copy:
                for r in rows[table]:
                    copy.write_row(r)


def _build_schemas(conn: psycopg.Connection[Any]) -> None:
    for stmt in (
        "DROP SCHEMA IF EXISTS audit CASCADE",
        "DROP SCHEMA IF EXISTS app CASCADE",
        "DROP SCHEMA IF EXISTS crm CASCADE",
        "CREATE SCHEMA crm",
        "CREATE SCHEMA app",
        "CREATE SCHEMA audit",
    ):
        conn.execute(stmt)
    _sql(conn, CRM_SCHEMA)
    _administrators(conn)
    _crm(conn)
    for name in APP_SCHEMAS + LAST_SCHEMAS:
        _sql(conn, name)


def _settings(conn: psycopg.Connection[Any], demo_safe: bool = True) -> None:
    for key, value in (
        ("zegar_demo", DEMO_CLOCK.isoformat()),
        ("inactivity_days", str(INACTIVITY_DAYS)),
        ("tryb_ai", DEMO_SAFE_AI if demo_safe else config.ai_mode()),
        ("tryb_poczty", DEMO_SAFE_MAIL if demo_safe else "gmail"),
    ):
        conn.execute("INSERT INTO app.ustawienia (klucz, wartosc) VALUES (%s, %s)", (key, value))


def _administrators(conn: psycopg.Connection[Any]) -> None:
    for id_, imie, nazwisko, tag, telefon in ADMINISTRATORS:
        conn.execute(
            "INSERT INTO crm.administrator (id, imie, nazwisko, email, telefon) VALUES (%s, %s, %s, %s, %s)",
            (id_, imie, nazwisko, config.plus_address(tag), telefon),
        )


def _users(conn: psycopg.Connection[Any]) -> None:
    for login, name, admin_id in USERS:
        conn.execute(
            "INSERT INTO app.uzytkownik (login, imie_nazwisko, rola, email, haslo_hash, administrator_id) "
            "VALUES (%s, %s, 'administrator', %s, %s, %s)",
            (login, name, config.plus_address(login), auth.hash_password(DEMO_PASSWORD), admin_id),
        )


def reset_demo(log: Log = lambda _msg: None, *, demo_safe: bool = True) -> dict[str, int]:
    """Rebuild everything and return row counts. demo_safe (the default, and Resetuj demo): stored AI
    answers only and the simulated mailbox; False: AI_MODE and real Gmail."""
    if not config.database_url():
        raise SeedError("Brak DATABASE_URL: uzupełnij plik .env albo zmienne w Render.")
    with db.tx(ACTOR, REASON) as conn:
        cache = _save_ai_cache(conn)
        log("Schematy crm, app, audit i dane CRM: buduję od nowa…")
        _build_schemas(conn)
        log("Ustawienia, użytkownicy, pamięć AI…")
        _settings(conn, demo_safe)
        _users(conn)
        _restore_ai_cache(conn, cache)
        counts: dict[str, int] = {}
        for label, table in (
            ("administratorzy", "crm.administrator"),
            ("wspolnoty", "crm.wspolnota"),
            ("lokale", "crm.lokal"),
            ("wlasciciele", "crm.wlasciciel"),
            ("kontrahenci", "crm.kontrahent"),
            ("uzytkownicy", "app.uzytkownik"),
            ("ustawienia", "app.ustawienia"),
            ("pamiec_ai", "app.ai_cache"),
            ("audyt", "audit.zmiana"),
        ):
            counts[label] = conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
    # The demo projects use the app's own services, which open their own transactions.
    counts.update(demo_projects.seed(log))
    return counts


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m db.seed", description=__doc__.split("\n\n")[0])
    parser.add_argument("--reset", action="store_true", help="drop and rebuild crm, app and audit (all data)")
    parser.add_argument("--na-zywo", action="store_true",
                        help="keep AI_MODE and real Gmail instead of the demo-safe modes")
    args = parser.parse_args(argv)
    if not args.reset:
        parser.print_help()
        return 2
    try:
        counts = reset_demo(log=print, demo_safe=not args.na_zywo)
    except (SeedError, db.DatabaseUnavailable, psycopg.Error) as e:
        print(f"Błąd: {e}", file=sys.stderr)
        return 1
    finally:
        db.close()
    print("Gotowe: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
