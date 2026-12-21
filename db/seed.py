"""Build the demo database (APP_SPEC 11 and 12).

    python -m db.seed --reset

Drops and rebuilds the schemas crm, app and audit in one transaction, so a failure leaves the
previous data in place. Opcje → Resetuj demo will call reset_demo() (Phase 3).

Phase 1 seeds the administrators, the settings and the three users. Later phases add the
synthetic CRM and the seven demo projects.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import psycopg

from app import auth, config, db

SQL_DIR = Path(__file__).resolve().parent
ACTOR = "seed"
REASON = "Resetuj demo"
# Order matters: audit.sql attaches its triggers to every table that exists when it runs.
SCHEMA_FILES = ("schema_crm.sql", "schema_app.sql", "audit.sql", "roles.sql")

DEMO_CLOCK = date(2027, 5, 17)   # "today" in the demo; Opcje can move it
INACTIVITY_DAYS = 5              # APP_SPEC 5.6 default
DEMO_PASSWORD = "123"            # APP_SPEC 3; the only password the repository may hold

# crm.administrator: property administrators, invented names. Bolek and Lolek are also app users.
ADMINISTRATORS = (
    (1, "Bolek", "Mazur", "bolek", "+48 501 100 201"),
    (2, "Lolek", "Kowal", "lolek", "+48 501 100 202"),
    (3, "Teresa", "Wilk", "twilk", "+48 501 100 203"),
)

# app.uzytkownik (APP_SPEC 3): equal rights; Bolek and Lolek link to their crm.administrator rows.
USERS = (
    ("admin", "Admin", None),
    ("bolek", "Bolek", 1),
    ("lolek", "Lolek", 2),
)

Log = Callable[[str], None]


class SeedError(RuntimeError):
    """The seed cannot run; the message says how to fix it."""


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
    for name in SCHEMA_FILES:
        conn.execute((SQL_DIR / name).read_text(encoding="utf-8"))  # no parameters: % stays literal


def _settings(conn: psycopg.Connection[Any]) -> None:
    for key, value in (
        ("zegar_demo", DEMO_CLOCK.isoformat()),
        ("inactivity_days", str(INACTIVITY_DAYS)),
        ("tryb_ai", config.ai_mode()),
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


def reset_demo(log: Log = lambda _msg: None) -> dict[str, int]:
    """Rebuild everything and return row counts."""
    if not config.database_url():
        raise SeedError("Brak DATABASE_URL: uzupełnij plik .env albo zmienne w Render.")
    with db.tx(ACTOR, REASON) as conn:
        log("Schematy crm, app, audit: buduję od nowa…")
        _build_schemas(conn)
        log("Administratorzy, ustawienia, użytkownicy…")
        _administrators(conn)
        _settings(conn)
        _users(conn)
        counts: dict[str, int] = {}
        for label, table in (
            ("administratorzy", "crm.administrator"),
            ("uzytkownicy", "app.uzytkownik"),
            ("ustawienia", "app.ustawienia"),
            ("audyt", "audit.zmiana"),
        ):
            counts[label] = conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
    return counts


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m db.seed", description=__doc__.split("\n\n")[0])
    parser.add_argument("--reset", action="store_true", help="drop and rebuild crm, app and audit (all data)")
    args = parser.parse_args(argv)
    if not args.reset:
        parser.print_help()
        return 2
    try:
        counts = reset_demo(log=print)
    except (SeedError, db.DatabaseUnavailable, psycopg.Error) as e:
        print(f"Błąd: {e}", file=sys.stderr)
        return 1
    finally:
        db.close()
    print("Gotowe: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
