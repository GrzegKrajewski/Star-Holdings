# Connecting another system to the Vava State Remonty database

*Single-file export, 2026-12-21. Contains the project's connection host but no passwords.*

Vava State Remonty keeps all its data in one Supabase Postgres database. Another system can work on the same data directly. It reads everything the app reads, and adds a defined set of records (notes, files, events, message drafts) that appear in the app and in its audit log. This guide is for the people building that system and for the database owner who gives them access.

## What's in this file

Everything another system needs, in one document. Passwords are not included: the database owner hands each system its own password separately.

1. [Before you start](#before-you-start)
2. [Get access (database owner)](#1-get-access-database-owner)
3. [Connect](#2-connect)
4. [Read](#3-read)
5. [Write](#4-write-role-in-integracja_rw)
6. [Step status: don't write it from outside (yet)](#5-step-status-dont-write-it-from-outside-yet)
7. [Check your integration](#6-check-your-integration)
8. [Links](#links)
9. [Appendix A: example client (Python)](#appendix-a-example-client-python)
10. [Appendix B: access rights (SQL)](#appendix-b-access-rights-sql)
11. [Appendix C: database reference](#appendix-c-database-reference) (every table and view, relationships, event types, process steps)

In the source repository the same material lives in `docs/integration/`, `db/integration.sql`, `db/app_schema.sql`, `db/audit.sql`, `mock_pack/crm/schema.sql` and the process templates `proces/*.yaml`.

## Before you start

- **This is a demo database.** „Resetuj demo” in Opcje, `python -m db.seed --reset` and every `pytest` run drop and rebuild the `crm`, `app` and `audit` schemas. Anything your system wrote disappears. Your login role survives, and its rights come back automatically because the reset re-applies the rights in [appendix B](#appendix-b-access-rights-sql). For anything beyond a demo, use a separate Supabase project.
- **The data is personal data**, even though it's fictional here: owners' names, emails, phones and bank accounts. Treat it as real. Don't copy it out of the database, don't send it to outside services, and don't write it to logs.
- **Code calculates, people decide.** The app computes every number (quantities, prices, charges) and derives every step status. Your system reads those; it doesn't recompute them and present the result as fact.

## 1. Get access (database owner)

The database has two group roles. Each system logs in with its own role, which belongs to one of them:

| Group | Can |
|---|---|
| `integracja_ro` | Read every table and view in `crm` and `app`. App users' password hashes and the audit log stay hidden |
| `integracja_rw` | Everything `integracja_ro` can, plus: add notes, files, events and message drafts; edit or soft-delete notes and files |

Nobody outside the app can change projects, scope, positions, the CRM, the status cache or the audit log. Those changes go through the app, which applies the rules (derived status, four-eyes approval, the email allowlist).

Steps for the owner:

1. **Once:** reset the demo (Opcje → Demo → „Resetuj demo”, or `python -m db.seed --reset`). This creates the two group roles and installs the current audit trigger, which lets external writes be audited. Databases seeded before this pack have neither.
2. In the Supabase dashboard, open the project's **SQL Editor** and create one login role per system. Use lowercase letters, digits and underscores in the name, and no dots:

   ```sql
   -- read only
   CREATE ROLE system_nazwa LOGIN PASSWORD '<generated, at least 12 characters>' IN ROLE integracja_ro;
   -- or: read plus the writes in section 4
   CREATE ROLE system_nazwa LOGIN PASSWORD '<generated, at least 12 characters>' IN ROLE integracja_rw;
   ```

3. Hand the password over through a password manager, never in chat, email, code or the repository. Never give out the `postgres` password: it has admin rights over the whole project.
4. Later:
   - rotate the password: `ALTER ROLE system_nazwa PASSWORD '…';`
   - suspend the system: `ALTER ROLE system_nazwa NOLOGIN;`
   - remove it: `DROP ROLE system_nazwa;`

## 2. Connect

Use Supabase's **session pooler**. It works over IPv4 and IPv6, on port 5432:

```
postgresql://<role>.hvxfogpfilnlpsmckyyy:<password>@aws-1-eu-central-1.pooler.supabase.com:5432/postgres?sslmode=require
```

- **This project:** project ref `hvxfogpfilnlpsmckyyy`, pooler host `aws-1-eu-central-1.pooler.supabase.com`. Both are shown in the Supabase dashboard under **Connect** → *Session pooler*: `https://supabase.com/dashboard/project/hvxfogpfilnlpsmckyyy?showConnect=true&method=session` (needs access to the project). `<role>` and `<password>` come from the database owner.
- **The username** is your role, a dot, and the project ref, e.g. `system_nazwa.hvxfogpfilnlpsmckyyy`. That is how the pooler knows which project you mean.
- **Special characters** in the password must be percent-encoded in the URL.
- **SSL:** `sslmode=require` encrypts the connection. To also verify the server, download the CA certificate from the project's Database settings and use `sslmode=verify-full` with `sslrootcert=<file>`.
- **Keep your pool small** (2–4 connections). The shared pooler gives each role its own pool, so you don't take connections from the app, but the database's total is limited.
- **Other ways in:**
  - The *transaction pooler* (port 6543) suits short, stateless requests. It doesn't support prepared statements, so turn them off in your driver (asyncpg `statement_cache_size=0`, Prisma `pgbouncer=true`, JDBC `prepareThreshold=0`, Postgres.js `prepare: false`). The write pattern below still works there, because its settings last for one transaction only.
  - The *direct connection* (`db.hvxfogpfilnlpsmckyyy.supabase.co:5432`) is IPv6-only unless the project buys the IPv4 add-on.
- **Not available: the Supabase Data API (REST).** Our schemas are closed to the API roles (`anon`, `authenticated`) on purpose. Opening them would need Row Level Security policies on every table. Use a Postgres connection.

## 3. Read

- **Start from the views.** Their column names are stable; tables may gain columns.

  | View | One row per |
  |---|---|
  | `app.v_projekt_status` | live project: current step, waiting on, days waiting, Kanban column, flag |
  | `app.v_lokal_projektu` | lokal in a project's scope: measurements, readiness, owner contact |
  | `crm.v_lokal` | lokal: building, klatka, pion, floor, areas, owner, contact |
  | `crm.v_kontakt` | lokal: contact channel (`email` or `telefon`) |
  | `crm.v_zarzad` | board member: who signs for a wspólnota |
  | `crm.v_budynek` | building: sizing, balconies, owners without email |

- **"Today" is the demo clock,** not the server date: `app.ustawienia` row `zegar_demo`. „Days waiting” and the inactivity flag count on it.
- **Times** in `app` are `timestamp` columns without a time zone, holding Warsaw local time on the demo clock. `audit.zmiana.czas` is real time, with a time zone.
- **Money and areas** are `numeric`. Read them into a decimal type, never a float.
- **Nothing is hard-deleted.** Filter `usunieto IS NULL` on `app.projekt`, `app.notatka` and `app.plik`; `app.v_projekt_status` already leaves out deleted projects.
- **Steps have two numbers.** `krok` in events and in `app.projekt_stan` is the step's stable id. The app shows a positional number instead: in the balcony process, id `7.1` shows as 2.1. Both are listed per template in [Process templates](#process-templates).

Examples:

```sql
-- The board
SELECT kod, nazwa, kolumna, krok, krok_nazwa, czeka_na, dni_oczekiwania, flaga
FROM app.v_projekt_status ORDER BY kolumna, kod;

-- Projects waiting more than 7 days on the demo clock
SELECT kod, krok_nazwa, czeka_na, dni_oczekiwania FROM app.v_projekt_status WHERE dni_oczekiwania > 7;

-- Owners in a project's scope without email (they need a phone call)
SELECT numer_lokalu, wlasciciel, telefon FROM app.v_lokal_projektu
WHERE projekt_kod = 'PRJ-BIE-2027-01' AND dotyczy AND email IS NULL;

-- What happened in a project, newest first
SELECT z.czas, z.typ, z.krok, z.aktor, z.dane
FROM app.zdarzenie z JOIN app.projekt p ON p.id = z.projekt_id
WHERE p.kod = 'PRJ-BIE-2027-01' ORDER BY z.czas DESC, z.id DESC;
```

## 4. Write (role in `integracja_rw`)

Every write is one transaction, and its first statement says who acts and why:

```sql
BEGIN;
SELECT set_config('app.actor', 'system:nazwa', true),
       set_config('app.reason', 'Notatka z aplikacji terenowej', true);
-- your INSERT / UPDATE statements
COMMIT;
```

- **The audit trigger** stores `app.actor` and `app.reason` with every changed row. Skip them and the change is still logged, but as `db:<your role>` with no reason.
- **The actor** is `system:<name>`, or `system:<name>:<user>` when a person in your system acted. Put the same value in the author columns (`autor`, `dodal`, `utworzyl`, `aktor`, `usunal`).
- **Times you write** (`utworzono`, `dodano`, `czas`, `usunieto`) are demo-clock "now":

  ```sql
  SELECT COALESCE((SELECT wartosc::date FROM app.ustawienia WHERE klucz = 'zegar_demo'),
                  (now() AT TIME ZONE 'Europe/Warsaw')::date)
         + (now() AT TIME ZONE 'Europe/Warsaw')::time(0) AS teraz;
  ```

- **Pair each change with its event,** as the app does. Events and notes count as activity on the board.

| To | Write | Then insert into `app.zdarzenie` |
|---|---|---|
| Add a note | `INSERT INTO app.notatka (projekt_id, krok, autor, tresc, utworzono)`. `krok` is a step id, or `NULL` for the whole project | `notatka_dodana`, `dane = {"notatka_id": …}` |
| Edit a note | `UPDATE app.notatka SET tresc = …, edytowano = …` | `notatka_edytowana`, same `dane` |
| Remove a note | `UPDATE app.notatka SET usunieto = …, usunal = …` (never `DELETE`) | `notatka_usunieta`, same `dane` |
| Attach a file | `INSERT INTO app.plik (projekt_id, krok, nazwa, opis, typ_mime, rozmiar, dane, dodal, dodano)`, at most 25 MB | `plik_dodany`, `dane = {"plik_id": …, "nazwa": …}` |
| Remove a file | `UPDATE app.plik SET usunieto = …, usunal = …` | `plik_usuniety`, same `dane` |
| Propose a message | `INSERT INTO app.wiadomosc (…, status = 'szkic')`. Take recipients from the CRM views only; they must match the demo allowlist (`ALLOWED_EMAIL_PATTERN`; ask the owner). The app shows drafts from build block B3 onward, and a person passes them on | none |
| Record anything else | `INSERT INTO app.zdarzenie` with your own type, prefixed `ext_` (e.g. `ext_wizyta_na_budowie`) and details in `dane` | that row is the event |

The database refuses the rest:
- changing or deleting events and audit rows (append-only triggers);
- `DELETE` on any table;
- writes to projects, scope, positions, the CRM and the status cache (no rights).

## 5. Step status: don't write it from outside (yet)

The app's engine works out each project's current step from its events. It reads `proces/*.yaml`, runs in Python, and stores the result in `app.projekt_stan` each time the app logs an event. It doesn't run inside the database.

So if your system inserted a step's completing event (the `konczy` types in [Process templates](#process-templates)), the board would keep showing the old step until the app next logs an event for that project. The same applies to the marks `krok_oznaczony`, `krok_pominiety` and `krok_cofniety`. Your role can technically insert any event type: don't insert those.

To move a project forward, add a note or a message draft and let a person complete the step in the app. If a system really must complete steps, the fix is in the app: a database trigger that marks the cached status stale, plus a refresh when the app loads. Ask the owner.

## 6. Check your integration

1. Put your connection string in the environment variable `VAVA_DATABASE_URL`, then run the example from [appendix A](#appendix-a-example-client-python), saved as `example_client.py`. Its last command writes a note and rolls it back:

   ```
   pip install "psycopg[binary]"
   python example_client.py
   python example_client.py PRJ-BIE-2027-01
   python example_client.py PRJ-BIE-2027-01 --note "Test integracji" --dry-run
   ```

2. Drop `--dry-run`, then find the note in the app: open the project, tab Notatki. The change also shows in Dziennik zmian with your actor and reason.
3. The owner can list everything external systems did:

   ```sql
   SELECT czas, aktor, powod, tabela, operacja FROM audit.zmiana
   WHERE aktor LIKE 'system:%' ORDER BY id DESC LIMIT 50;
   ```

## Version

This export matches the database as of 2026-12-21. After a schema change, ask the owner for a fresh export.

## Links

- Supabase, connecting to Postgres: https://supabase.com/docs/guides/database/connecting-to-postgres
- Supabase, Postgres roles: https://supabase.com/docs/guides/database/postgres/roles
- Supabase, connection management and pool sizes: https://supabase.com/docs/guides/database/connection-management
- PostgreSQL, `GRANT`: https://www.postgresql.org/docs/current/sql-grant.html
- PostgreSQL, `set_config`: https://www.postgresql.org/docs/current/functions-admin.html#FUNCTIONS-ADMIN-SET
- psycopg 3 (Python driver): https://www.psycopg.org/psycopg3/docs/

## Appendix A: example client (Python)

Save as `example_client.py`. Needs Python 3.10+ and `pip install "psycopg[binary]"`; the connection string goes in the environment variable `VAVA_DATABASE_URL`.

```python
"""Example client for another system that shares the Vava State Remonty database.

It shows what every integration does: read through the views, take "now" from the demo
clock, and write inside one transaction that names the actor and the reason, pairing the
change with its event. See README.md for the rules.

Needs Python 3.10+ and psycopg 3:   pip install "psycopg[binary]"
Connection string in VAVA_DATABASE_URL (README.md, section 2):
    postgresql://<role>.<project-ref>:<password>@<pooler-host>:5432/postgres?sslmode=require

    python example_client.py                                      # the board
    python example_client.py PRJ-BIE-2027-01                      # one project
    python example_client.py PRJ-BIE-2027-01 --note "Tekst" --dry-run
                                                                  # add a note, then roll it back
Drop --dry-run to keep the note (needs a role in integracja_rw).
"""

from __future__ import annotations

import argparse
import os
import sys

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

# Your system's actor name. It is stored with every change in the audit log and shown in the
# app as the author. Use "system:<name>", or "system:<name>:<user>" when a person acted.
ACTOR = "system:przyklad"

# "Now" as the app sees it: the demo date with the current Warsaw time of day.
DEMO_NOW = """
    SELECT COALESCE((SELECT wartosc::date FROM app.ustawienia WHERE klucz = 'zegar_demo'),
                    (now() AT TIME ZONE 'Europe/Warsaw')::date)
           + (now() AT TIME ZONE 'Europe/Warsaw')::time(0) AS teraz
"""


def connect() -> psycopg.Connection:
    url = os.environ.get("VAVA_DATABASE_URL")
    if not url:
        sys.exit("Set VAVA_DATABASE_URL first (README.md, section 2).")
    return psycopg.connect(url, autocommit=True, row_factory=dict_row, connect_timeout=10)


def show_board(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        "SELECT kod, nazwa, kolumna, krok, krok_nazwa, dni_oczekiwania, flaga, zablokowany_powod "
        "FROM app.v_projekt_status ORDER BY kolumna, kod"
    ).fetchall()
    today = conn.execute(DEMO_NOW).fetchone()["teraz"].date()
    print(f"Board on {today:%Y-%m-%d} (demo clock), {len(rows)} projects")
    for r in rows:
        step = f"krok {r['krok']} {r['krok_nazwa']}" if r["krok"] else "wszystkie kroki zakończone"
        extra = r["flaga"] or r["zablokowany_powod"] or ""
        print(f"  {r['kolumna']:<17} {r['kod']:<16} {step}  {extra}".rstrip())


def show_project(conn: psycopg.Connection, kod: str) -> None:
    status = conn.execute("SELECT * FROM app.v_projekt_status WHERE kod = %s", (kod,)).fetchone()
    if status is None:
        sys.exit(f"No live project {kod}.")
    print(f"{status['kod']}  {status['nazwa']}")
    print(f"  column: {status['kolumna']}; step {status['krok']} {status['krok_nazwa'] or ''}")
    print(f"  waiting on: {status['czeka_na'] or '-'}; days waiting: {status['dni_oczekiwania']}")
    # Counts only: owner names and contacts are personal data and stay in the database.
    rows = conn.execute(
        "SELECT gotowosc, count(*) AS n, count(*) FILTER (WHERE email IS NULL) AS bez_emaila "
        "FROM app.v_lokal_projektu WHERE projekt_kod = %s AND dotyczy GROUP BY gotowosc ORDER BY gotowosc",
        (kod,),
    ).fetchall()
    for r in rows:
        print(f"  lokale '{r['gotowosc']}': {r['n']} (bez e-maila: {r['bez_emaila']})")


def add_note(conn: psycopg.Connection, kod: str, text: str, krok: str | None, dry_run: bool) -> None:
    """Add a note the way the app does: the note row plus its `notatka_dodana` event."""
    with conn.transaction(force_rollback=dry_run):
        # First statement of every write: who acts and why (recorded by the audit trigger).
        conn.execute(
            "SELECT set_config('app.actor', %s, true), set_config('app.reason', %s, true)",
            (ACTOR, "Notatka z systemu przykładowego"),
        )
        project = conn.execute(
            "SELECT id FROM app.projekt WHERE kod = %s AND usunieto IS NULL", (kod,)
        ).fetchone()
        if project is None:
            raise SystemExit(f"No live project {kod}.")
        now = conn.execute(DEMO_NOW).fetchone()["teraz"]
        note = conn.execute(
            "INSERT INTO app.notatka (projekt_id, krok, autor, tresc, utworzono) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (project["id"], krok, ACTOR, text.strip(), now),
        ).fetchone()
        conn.execute(
            "INSERT INTO app.zdarzenie (projekt_id, typ, krok, aktor, dane, czas) "
            "VALUES (%s, 'notatka_dodana', %s, %s, %s, %s)",
            (project["id"], krok, ACTOR, Jsonb({"notatka_id": note["id"]}), now),
        )
        print(f"Note {note['id']} added to {kod} at {now:%Y-%m-%d %H:%M} (demo time)"
              + (" and rolled back (--dry-run)." if dry_run else "."))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("kod", nargs="?", help="project code, e.g. PRJ-BIE-2027-01")
    ap.add_argument("--note", help="add this note to the project")
    ap.add_argument("--krok", help="step id for the note, e.g. 1.3 (default: the whole project)")
    ap.add_argument("--dry-run", action="store_true", help="roll the note back instead of keeping it")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Polish letters in any terminal
    with connect() as conn:
        if args.kod is None:
            show_board(conn)
        elif args.note:
            add_note(conn, args.kod, args.note, args.krok, args.dry_run)
        else:
            show_project(conn, args.kod)
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

## Appendix B: access rights (SQL)

What the two groups may do, exactly as the database owner applies it. For reference; external systems don't run it.

```sql
-- Access for other systems that share this database (docs/integration/README.md).
-- Loaded by db/seed.py after roles.sql, so every demo reset re-applies it. Safe to run again.
--
-- Two group roles (NOLOGIN) hold the rights. Each external system logs in with its own role,
-- created once by the database owner as a member of one group (see the guide):
--   integracja_ro  reads crm and app tables and views; user passwords stay hidden
--   integracja_rw  integracja_ro plus: add notes, files, events and message drafts;
--                  edit or soft-delete notes and files
-- Nothing outside the app writes projects, the CRM, the status cache (app.projekt_stan) or the
-- audit log. Every change an external role makes is still audited (db/audit.sql).

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'integracja_ro') THEN
        CREATE ROLE integracja_ro NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'integracja_rw') THEN
        CREATE ROLE integracja_rw NOLOGIN IN ROLE integracja_ro;
    END IF;
EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'integration.sql: no right to create roles; integration access skipped';
END $$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'integracja_ro')
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'integracja_rw') THEN
        RETURN;
    END IF;

    -- Read: every table and view in crm and app (views included in ALL TABLES).
    GRANT USAGE ON SCHEMA crm, app TO integracja_ro;
    GRANT SELECT ON ALL TABLES IN SCHEMA crm TO integracja_ro;
    GRANT SELECT ON ALL TABLES IN SCHEMA app TO integracja_ro;
    -- ... except the password hashes of the app's users.
    REVOKE SELECT ON app.uzytkownik FROM integracja_ro;
    GRANT SELECT (id, login, imie_nazwisko, rola, email, administrator_id) ON app.uzytkownik TO integracja_ro;

    -- Write: append notes, files, events and message drafts; edit and soft-delete notes and files.
    GRANT INSERT ON app.notatka, app.plik, app.zdarzenie, app.wiadomosc TO integracja_rw;
    GRANT UPDATE (tresc, edytowano, usunieto, usunal) ON app.notatka TO integracja_rw;
    GRANT UPDATE (opis, usunieto, usunal) ON app.plik TO integracja_rw;
END $$;
```

## Appendix C: database reference

Generated from the live database on 2026-12-21. Row counts are demo data.

### Overview

| Relation | Kind | Rows now | What it holds |
|---|---|---|---|
| `crm.administrator` | table | 4 | Property administrators (Spółka A employees). Each runs several wspólnoty. |
| `crm.wspolnota` | table | 5 | Homeowners' associations (the clients). `kod` is the short code used in project codes, e.g. WM-BIE. |
| `crm.budynek` | table | 57 | Buildings of a wspólnota, with address and size. |
| `crm.klatka` | table | 184 | Staircases (entrances) of a building. |
| `crm.wlasciciel` | table | 3237 | Owners of lokale. Personal data: names, email (NULL = none on file), phone, bank account. |
| `crm.lokal` | table | 3362 | Flats. `numer_lokalu` is building-wide as in the address („m. 17”); `pion` is the vertical stack. |
| `crm.zarzad_czlonek` | table | 20 | Board (zarząd) members; each is an owner of a lokal in the same wspólnota. |
| `crm.kontrahent` | table | 8 | Contractors and construction inspectors (vendor register). |
| `crm.v_lokal` | view | 3362 | One row per lokal with building, klatka, owner and contact. Start here for most CRM questions. |
| `crm.v_kontakt` | view | 3362 | Contact list per lokal with `kanal_kontaktu` (`email` or `telefon`). |
| `crm.v_budynek` | view | 57 | Building sizing: lokale, balconies, balcony area, owners without email. |
| `crm.v_zarzad` | view | 20 | Who signs for a wspólnota, with contacts and the number of signatures required. |
| `app.uzytkownik` | table | 3 | Users of the app and their role. The password hash is not readable by integration roles. |
| `app.projekt` | table | 7 | One row per renovation project. `szablon` names the process template (proces/<szablon>.yaml); `zakres` is the scope as JSON. Soft-deleted when `usunieto` is set. |
| `app.projekt_lokal` | table | 171 | Lokale in a project's scope: register vs measured m², readiness before the start. |
| `app.pozycja` | table | 62 | Work positions of a project (bill of quantities) with quantities from the CRM or typed in. |
| `app.plik` | table | 0 | Attachments, stored as bytes in `dane`. Soft-deleted when `usunieto` is set. |
| `app.oferta` | table | 0 | Offers from contractors or inspectors (filled from build block B4). |
| `app.oferta_pozycja` | table | 0 | Unit prices per position of an offer (B4). |
| `app.umowa` | table | 0 | Contracts with the chosen contractor or inspector (B4). |
| `app.podpis` | table | 0 | Signatures on a contract: who signed and when (B3). |
| `app.faktura` | table | 0 | Invoices parsed from KSeF XML, with the check result in `kontrola` (B4). |
| `app.rozdzielnik` | table | 0 | Cost-allocation sheets per project, with four-eyes approval (B4). |
| `app.rozdzielnik_pozycja` | table | 0 | Charge per lokal in a rozdzielnik (B4). |
| `app.wiadomosc` | table | 0 | Outbound messages: drafts, messages passed to Gmail, call scripts (B3). |
| `app.notatka` | table | 0 | Notes on a project or one of its steps (`krok`). Soft-deleted when `usunieto` is set. |
| `app.zdarzenie` | table | 73 | Business events, append-only. Step status is derived from them. Times are demo-clock Warsaw time. |
| `app.ustawienia` | table | 2 | Settings: `zegar_demo` (the demo date that counts as today), `inactivity_days`. |
| `app.projekt_stan` | table | 7 | Derived cache of each project's current step, written by the app after every event. Read it, never write it. |
| `app.v_projekt_status` | view | 7 | One row per live project: current step, waiting on, days waiting, last activity, Kanban column and flag. Column names are stable. |
| `app.v_lokal_projektu` | view | 171 | One row per lokal in a project's scope, with measurements, readiness and owner contact. Column names are stable. |
| `audit.zmiana` | table | 246 | Every insert, update and delete in crm and app: old and new row, actor, reason. Append-only; not readable by integration roles. |

Row counts are from the demo data at generation time.

### Relationships

Foreign keys between tables (`crm_lokal` = `crm.lokal`).

```mermaid
erDiagram
    crm_administrator ||--o{ crm_wspolnota : administrator_id
    crm_wspolnota ||--o{ crm_budynek : wspolnota_id
    crm_budynek ||--o{ crm_klatka : budynek_id
    crm_klatka ||--o{ crm_lokal : klatka_id
    crm_wlasciciel ||--o{ crm_lokal : wlasciciel_id
    crm_wlasciciel ||--o{ crm_zarzad_czlonek : wlasciciel_id
    crm_wspolnota ||--o{ crm_zarzad_czlonek : wspolnota_id
    crm_administrator ||--o{ app_uzytkownik : administrator_id
    crm_administrator ||--o{ app_projekt : administrator_id
    crm_budynek ||--o{ app_projekt : budynek_id
    crm_wspolnota ||--o{ app_projekt : wspolnota_id
    crm_lokal ||--o{ app_projekt_lokal : lokal_id
    app_projekt ||--o{ app_projekt_lokal : projekt_id
    app_projekt ||--o{ app_pozycja : projekt_id
    app_projekt ||--o{ app_plik : projekt_id
    crm_kontrahent ||--o{ app_oferta : kontrahent_id
    app_plik ||--o{ app_oferta : plik_id
    app_projekt ||--o{ app_oferta : projekt_id
    app_oferta ||--o{ app_oferta_pozycja : oferta_id
    crm_kontrahent ||--o{ app_umowa : kontrahent_id
    app_projekt ||--o{ app_umowa : projekt_id
    crm_kontrahent ||--o{ app_podpis : kontrahent_id
    app_umowa ||--o{ app_podpis : umowa_id
    crm_wlasciciel ||--o{ app_podpis : wlasciciel_id
    crm_kontrahent ||--o{ app_faktura : kontrahent_id
    app_faktura ||--o{ app_faktura : korygowana_id
    app_plik ||--o{ app_faktura : plik_id
    app_projekt ||--o{ app_faktura : projekt_id
    app_projekt ||--o{ app_rozdzielnik : projekt_id
    crm_lokal ||--o{ app_rozdzielnik_pozycja : lokal_id
    app_rozdzielnik ||--o{ app_rozdzielnik_pozycja : rozdzielnik_id
    crm_kontrahent ||--o{ app_wiadomosc : do_kontrahent_id
    crm_wlasciciel ||--o{ app_wiadomosc : do_wlasciciel_id
    app_projekt ||--o{ app_wiadomosc : projekt_id
    app_projekt ||--o{ app_notatka : projekt_id
    app_projekt ||--o{ app_zdarzenie : projekt_id
    app_projekt ||--o{ app_projekt_stan : projekt_id
```

### Schema `crm`

#### `crm.administrator` (table)

Property administrators (Spółka A employees). Each runs several wspólnoty.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | integer | no |  | PK |
| `imie` | text | no |  |  |
| `nazwisko` | text | no |  |  |
| `email` | text | no |  |  |
| `telefon` | text | no |  |  |

Rules: `UNIQUE (email)`

#### `crm.wspolnota` (table)

Homeowners' associations (the clients). `kod` is the short code used in project codes, e.g. WM-BIE.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | integer | no |  | PK |
| `kod` | text | no |  |  |
| `nazwa` | text | no |  |  |
| `dzielnica` | text | no |  |  |
| `nip` | text | no |  |  |
| `administrator_id` | integer | no |  | → `crm.administrator.id` |
| `wymagane_podpisy_zarzadu` | integer | no | 2 |  |

Rules: `CHECK ((wymagane_podpisy_zarzadu >= 1))`; `UNIQUE (kod)`; `UNIQUE (nip)`

#### `crm.budynek` (table)

Buildings of a wspólnota, with address and size.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | integer | no |  | PK |
| `wspolnota_id` | integer | no |  | → `crm.wspolnota.id` |
| `oznaczenie` | text | no |  |  |
| `ulica` | text | no |  |  |
| `numer` | text | no |  |  |
| `kod_pocztowy` | text | no |  |  |
| `miasto` | text | no | 'Warszawa'::text |  |
| `rok_budowy` | integer | no |  |  |
| `technologia` | text | no |  |  |
| `liczba_pieter` | integer | no |  |  |
| `liczba_klatek` | integer | no |  |  |
| `lokali_na_pietrze` | integer | no |  |  |
| `liczba_lokali` | integer | no |  |  |
| `ma_winde` | integer | no |  |  |

Rules: `CHECK ((kod_pocztowy ~~ '__-___'::text))`; `CHECK ((liczba_klatek >= 1))`; `CHECK ((liczba_lokali >= 0))`; `CHECK ((liczba_pieter >= 0))`; `CHECK ((lokali_na_pietrze >= 1))`; `CHECK ((ma_winde = ANY (ARRAY[0, 1])))`; `CHECK ((technologia = ANY (ARRAY['cegła'::text, 'wielka płyta'::text, 'monolit'::text])))`; `UNIQUE (ulica, numer, miasto)`; `UNIQUE (wspolnota_id, oznaczenie)`

#### `crm.klatka` (table)

Staircases (entrances) of a building.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | integer | no |  | PK |
| `budynek_id` | integer | no |  | → `crm.budynek.id` |
| `numer` | integer | no |  |  |

Rules: `CHECK ((numer >= 1))`; `UNIQUE (budynek_id, numer)`

#### `crm.wlasciciel` (table)

Owners of lokale. Personal data: names, email (NULL = none on file), phone, bank account.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | integer | no |  | PK |
| `imie` | text | no |  |  |
| `nazwisko` | text | no |  |  |
| `email` | text | yes |  |  |
| `telefon` | text | no |  |  |
| `rachunek_bankowy` | text | yes |  |  |

Rules: `UNIQUE (email)`

#### `crm.lokal` (table)

Flats. `numer_lokalu` is building-wide as in the address („m. 17”); `pion` is the vertical stack.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | integer | no |  | PK |
| `klatka_id` | integer | no |  | → `crm.klatka.id` |
| `wlasciciel_id` | integer | no |  | → `crm.wlasciciel.id` |
| `numer_lokalu` | integer | no |  |  |
| `pietro` | integer | no |  |  |
| `pion` | integer | no |  |  |
| `liczba_pokoi` | integer | no |  |  |
| `powierzchnia_m2` | numeric(6,2) | no |  |  |
| `udzial` | numeric(8,6) | no |  |  |
| `liczba_balkonow` | integer | no | 0 |  |
| `powierzchnia_balkonow_m2` | numeric(5,2) | no | 0 |  |

Rules: `CHECK (((liczba_balkonow = 0) = (powierzchnia_balkonow_m2 = (0)::numeric)))`; `CHECK ((liczba_balkonow >= 0))`; `CHECK ((liczba_pokoi >= 1))`; `CHECK ((pietro >= 0))`; `CHECK ((pion >= 1))`; `CHECK ((powierzchnia_balkonow_m2 >= (0)::numeric))`; `CHECK ((powierzchnia_m2 > (0)::numeric))`; `CHECK (((udzial > (0)::numeric) AND (udzial <= (1)::numeric)))`; `UNIQUE (klatka_id, numer_lokalu)`; `UNIQUE (klatka_id, pietro, pion)`

#### `crm.zarzad_czlonek` (table)

Board (zarząd) members; each is an owner of a lokal in the same wspólnota.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | integer | no |  | PK |
| `wspolnota_id` | integer | no |  | → `crm.wspolnota.id` |
| `wlasciciel_id` | integer | no |  | → `crm.wlasciciel.id` |
| `funkcja` | text | no |  |  |

Rules: `CHECK ((funkcja = ANY (ARRAY['prezes zarządu'::text, 'członek zarządu'::text])))`; `UNIQUE (wspolnota_id, wlasciciel_id)`

#### `crm.kontrahent` (table)

Contractors and construction inspectors (vendor register).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | integer | no |  | PK |
| `typ` | text | no |  |  |
| `nazwa` | text | no |  |  |
| `nip` | text | no |  |  |
| `ulica` | text | no |  |  |
| `numer` | text | no |  |  |
| `kod_pocztowy` | text | no |  |  |
| `miasto` | text | no |  |  |
| `osoba_kontaktowa` | text | no |  |  |
| `email` | text | no |  |  |
| `telefon` | text | no |  |  |
| `rachunek_bankowy` | text | yes |  |  |
| `uprawnienia` | text | yes |  |  |

Rules: `CHECK ((kod_pocztowy ~~ '__-___'::text))`; `CHECK ((typ = ANY (ARRAY['wykonawca'::text, 'inspektor nadzoru'::text])))`; `UNIQUE (email)`; `UNIQUE (nip)`

#### `crm.v_lokal` (view)

One row per lokal with building, klatka, owner and contact. Start here for most CRM questions.

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `lokal_id` | integer |  |  |  |
| `wspolnota_id` | integer |  |  |  |
| `wspolnota_kod` | text |  |  |  |
| `wspolnota` | text |  |  |  |
| `dzielnica` | text |  |  |  |
| `administrator` | text |  |  |  |
| `budynek_id` | integer |  |  |  |
| `budynek` | text |  |  |  |
| `adres_budynku` | text |  |  |  |
| `kod_pocztowy` | text |  |  |  |
| `klatka` | integer |  |  |  |
| `pietro` | integer |  |  |  |
| `pion` | integer |  |  |  |
| `numer_lokalu` | integer |  |  |  |
| `adres_lokalu` | text |  |  |  |
| `liczba_pokoi` | integer |  |  |  |
| `powierzchnia_m2` | numeric(6,2) |  |  |  |
| `udzial` | numeric(8,6) |  |  |  |
| `ma_balkon` | integer |  |  |  |
| `liczba_balkonow` | integer |  |  |  |
| `powierzchnia_balkonow_m2` | numeric(5,2) |  |  |  |
| `wlasciciel_id` | integer |  |  |  |
| `imie` | text |  |  |  |
| `nazwisko` | text |  |  |  |
| `email` | text |  |  |  |
| `telefon` | text |  |  |  |
| `rachunek_bankowy` | text |  |  |  |

#### `crm.v_kontakt` (view)

Contact list per lokal with `kanal_kontaktu` (`email` or `telefon`).

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `wspolnota_kod` | text |  |  |  |
| `budynek_id` | integer |  |  |  |
| `adres_budynku` | text |  |  |  |
| `klatka` | integer |  |  |  |
| `numer_lokalu` | integer |  |  |  |
| `adres_lokalu` | text |  |  |  |
| `wlasciciel_id` | integer |  |  |  |
| `imie` | text |  |  |  |
| `nazwisko` | text |  |  |  |
| `email` | text |  |  |  |
| `telefon` | text |  |  |  |
| `kanal_kontaktu` | text |  |  |  |

#### `crm.v_budynek` (view)

Building sizing: lokale, balconies, balcony area, owners without email.

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `budynek_id` | integer |  |  |  |
| `wspolnota_kod` | text |  |  |  |
| `dzielnica` | text |  |  |  |
| `oznaczenie` | text |  |  |  |
| `adres` | text |  |  |  |
| `kod_pocztowy` | text |  |  |  |
| `rok_budowy` | integer |  |  |  |
| `technologia` | text |  |  |  |
| `liczba_pieter` | integer |  |  |  |
| `liczba_klatek` | integer |  |  |  |
| `lokali_na_pietrze` | integer |  |  |  |
| `liczba_lokali` | integer |  |  |  |
| `ma_winde` | integer |  |  |  |
| `administrator` | text |  |  |  |
| `powierzchnia_lokali_m2` | numeric |  |  |  |
| `lokale_z_balkonem` | bigint |  |  |  |
| `powierzchnia_balkonow_m2` | numeric |  |  |  |
| `lokale_bez_emaila` | bigint |  |  |  |

#### `crm.v_zarzad` (view)

Who signs for a wspólnota, with contacts and the number of signatures required.

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `wspolnota_id` | integer |  |  |  |
| `wspolnota_kod` | text |  |  |  |
| `wymagane_podpisy_zarzadu` | integer |  |  |  |
| `funkcja` | text |  |  |  |
| `wlasciciel_id` | integer |  |  |  |
| `imie` | text |  |  |  |
| `nazwisko` | text |  |  |  |
| `email` | text |  |  |  |
| `telefon` | text |  |  |  |

### Schema `app`

#### `app.uzytkownik` (table)

Users of the app and their role. The password hash is not readable by integration roles.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `login` | text | no |  |  |
| `imie_nazwisko` | text | no |  |  |
| `rola` | text | no |  |  |
| `email` | text | yes |  |  |
| `haslo_hash` | text | no |  |  |
| `administrator_id` | integer | yes |  | → `crm.administrator.id` |

Rules: `CHECK ((rola = ANY (ARRAY['administrator'::text, 'zatwierdzajacy'::text, 'ksiegowosc'::text])))`; `UNIQUE (login)`

#### `app.projekt` (table)

One row per renovation project. `szablon` names the process template (proces/<szablon>.yaml); `zakres` is the scope as JSON. Soft-deleted when `usunieto` is set.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `kod` | text | no |  |  |
| `nazwa` | text | no |  |  |
| `szablon` | text | no |  |  |
| `wspolnota_id` | integer | no |  | → `crm.wspolnota.id` |
| `budynek_id` | integer | no |  | → `crm.budynek.id` |
| `administrator_id` | integer | no |  | → `crm.administrator.id` |
| `zakres` | jsonb | no |  |  |
| `start_plan` | date | yes |  |  |
| `koniec_plan` | date | yes |  |  |
| `start_rzeczywisty` | date | yes |  |  |
| `uchwala_nr` | text | yes |  |  |
| `uchwala_data` | date | yes |  |  |
| `budzet_plan` | numeric(12,2) | yes |  |  |
| `skrzynka_alias` | text | yes |  |  |
| `zablokowany` | boolean | no | false |  |
| `zablokowany_powod` | text | yes |  |  |
| `zablokowany_od` | timestamp without time zone | yes |  |  |
| `utworzono` | timestamp without time zone | no |  |  |
| `usunieto` | timestamp without time zone | yes |  |  |
| `usunal` | text | yes |  |  |

Rules: `CHECK (((NOT zablokowany) OR (zablokowany_powod IS NOT NULL)))`; `UNIQUE (kod)`

#### `app.projekt_lokal` (table)

Lokale in a project's scope: register vs measured m², readiness before the start.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `projekt_id` | bigint | no |  | PK → `app.projekt.id` |
| `lokal_id` | integer | no |  | PK → `crm.lokal.id` |
| `dotyczy` | boolean | no |  |  |
| `m2_ewidencja` | numeric(6,2) | yes |  |  |
| `m2_obmiar` | numeric(6,2) | yes |  |  |
| `gotowosc` | text | no | 'nie sprawdzono'::text |  |
| `gotowosc_opis` | text | yes |  |  |

Rules: `CHECK ((gotowosc = ANY (ARRAY['nie sprawdzono'::text, 'gotowy'::text, 'przeszkoda'::text, 'odmowa'::text, 'nie dotyczy'::text])))`

#### `app.pozycja` (table)

Work positions of a project (bill of quantities) with quantities from the CRM or typed in.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `projekt_id` | bigint | no |  | PK → `app.projekt.id` |
| `lp` | integer | no |  | PK |
| `opis` | text | no |  |  |
| `krotko` | text | yes |  |  |
| `jm` | text | no |  |  |
| `ilosc` | numeric(10,2) | yes |  |  |
| `kategoria` | text | yes |  |  |
| `zrodlo_ilosci` | text | no |  |  |

Rules: `CHECK ((zrodlo_ilosci = ANY (ARRAY['crm'::text, 'reczne'::text])))`

#### `app.plik` (table)

Attachments, stored as bytes in `dane`. Soft-deleted when `usunieto` is set.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `projekt_id` | bigint | no |  | → `app.projekt.id` |
| `krok` | text | yes |  |  |
| `nazwa` | text | no |  |  |
| `opis` | text | yes |  |  |
| `typ_mime` | text | no |  |  |
| `rozmiar` | integer | no |  |  |
| `dane` | bytea | no |  |  |
| `dodal` | text | no |  |  |
| `dodano` | timestamp without time zone | no |  |  |
| `usunieto` | timestamp without time zone | yes |  |  |
| `usunal` | text | yes |  |  |

#### `app.oferta` (table)

Offers from contractors or inspectors (filled from build block B4).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `projekt_id` | bigint | no |  | → `app.projekt.id` |
| `kontrahent_id` | integer | no |  | → `crm.kontrahent.id` |
| `data` | date | yes |  |  |
| `status` | text | no |  |  |
| `plik_id` | bigint | yes |  | → `app.plik.id` |
| `wpisal` | text | yes |  |  |
| `wpisano` | timestamp without time zone | yes |  |  |
| `gwarancja_lat` | integer | yes |  |  |
| `termin_tyg` | integer | yes |  |  |
| `start_od` | date | yes |  |  |
| `waznosc_dni` | integer | yes |  |  |
| `suma_oc` | numeric(12,2) | yes |  |  |
| `wylaczenia` | jsonb | yes |  |  |
| `wybrana` | boolean | no | false |  |

Rules: `CHECK ((status = ANY (ARRAY['otrzymana'::text, 'wpisana'::text, 'odrzucona'::text])))`

#### `app.oferta_pozycja` (table)

Unit prices per position of an offer (B4).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `oferta_id` | bigint | no |  | PK → `app.oferta.id` |
| `lp` | integer | no |  | PK |
| `cena_jedn_netto` | numeric(12,2) | yes |  |  |
| `ilosc_w_ofercie` | numeric(10,2) | yes |  |  |

#### `app.umowa` (table)

Contracts with the chosen contractor or inspector (B4).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `projekt_id` | bigint | no |  | → `app.projekt.id` |
| `kontrahent_id` | integer | no |  | → `crm.kontrahent.id` |
| `numer` | text | no |  |  |
| `data` | date | yes |  |  |
| `wartosc_netto` | numeric(12,2) | yes |  |  |
| `stawka_vat` | numeric(4,2) | yes |  |  |

#### `app.podpis` (table)

Signatures on a contract: who signed and when (B3).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `umowa_id` | bigint | no |  | → `app.umowa.id` |
| `rola` | text | no |  |  |
| `wlasciciel_id` | integer | yes |  | → `crm.wlasciciel.id` |
| `kontrahent_id` | integer | yes |  | → `crm.kontrahent.id` |
| `podpisano` | date | yes |  |  |

Rules: `CHECK ((rola = ANY (ARRAY['zarzad'::text, 'wykonawca'::text, 'inspektor'::text])))`

#### `app.faktura` (table)

Invoices parsed from KSeF XML, with the check result in `kontrola` (B4).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `projekt_id` | bigint | no |  | → `app.projekt.id` |
| `kontrahent_id` | integer | no |  | → `crm.kontrahent.id` |
| `numer` | text | no |  |  |
| `data` | date | yes |  |  |
| `rodzaj` | text | no |  |  |
| `nr_ksef` | text | yes |  |  |
| `netto` | numeric(12,2) | yes |  |  |
| `vat` | numeric(12,2) | yes |  |  |
| `brutto` | numeric(12,2) | yes |  |  |
| `linie` | jsonb | yes |  |  |
| `korygowana_id` | bigint | yes |  | → `app.faktura.id` |
| `kontrola` | jsonb | yes |  |  |
| `plik_id` | bigint | yes |  | → `app.plik.id` |

Rules: `CHECK ((rodzaj = ANY (ARRAY['VAT'::text, 'KOR'::text])))`

#### `app.rozdzielnik` (table)

Cost-allocation sheets per project, with four-eyes approval (B4).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `projekt_id` | bigint | no |  | → `app.projekt.id` |
| `numer` | text | no |  |  |
| `status` | text | no |  |  |
| `obliczyl` | text | no |  |  |
| `obliczono` | timestamp without time zone | no |  |  |
| `zatwierdzil` | text | yes |  |  |
| `zatwierdzono` | timestamp without time zone | yes |  |  |
| `cena_netto` | numeric(12,2) | yes |  |  |
| `cena_brutto` | numeric(12,2) | yes |  |  |
| `suma` | numeric(12,2) | yes |  |  |
| `cel` | numeric(12,2) | yes |  |  |
| `roznica_fundusz` | numeric(12,2) | yes |  |  |

Rules: `CHECK ((status = ANY (ARRAY['szkic'::text, 'zatwierdzony'::text, 'wyslany'::text])))`

#### `app.rozdzielnik_pozycja` (table)

Charge per lokal in a rozdzielnik (B4).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `rozdzielnik_id` | bigint | no |  | PK → `app.rozdzielnik.id` |
| `lokal_id` | integer | no |  | PK → `crm.lokal.id` |
| `m2` | numeric(6,2) | no |  |  |
| `kwota_dokladna` | numeric(14,5) | no |  |  |
| `kwota` | numeric(12,2) | no |  |  |

#### `app.wiadomosc` (table)

Outbound messages: drafts, messages passed to Gmail, call scripts (B3).

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `projekt_id` | bigint | no |  | → `app.projekt.id` |
| `krok` | text | yes |  |  |
| `szablon` | text | no |  |  |
| `kanal` | text | no |  |  |
| `do_adres` | text | yes |  |  |
| `do_wlasciciel_id` | integer | yes |  | → `crm.wlasciciel.id` |
| `do_kontrahent_id` | integer | yes |  | → `crm.kontrahent.id` |
| `temat` | text | yes |  |  |
| `tresc_szkic` | text | yes |  |  |
| `tresc_wyslana` | text | yes |  |  |
| `zalaczniki` | jsonb | yes |  |  |
| `status` | text | no |  |  |
| `tryb` | text | yes |  |  |
| `link` | text | yes |  |  |
| `utworzyl` | text | no |  |  |
| `przekazal` | text | yes |  |  |
| `utworzono` | timestamp without time zone | no |  |  |
| `przekazano` | timestamp without time zone | yes |  |  |
| `edytowano` | boolean | no | false |  |
| `wynik_rozmowy` | text | yes |  |  |

Rules: `CHECK ((kanal = ANY (ARRAY['email'::text, 'telefon'::text, 'druk'::text])))`; `CHECK ((status = ANY (ARRAY['szkic'::text, 'przekazana'::text, 'zapisana'::text, 'anulowana'::text])))`

#### `app.notatka` (table)

Notes on a project or one of its steps (`krok`). Soft-deleted when `usunieto` is set.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `projekt_id` | bigint | no |  | → `app.projekt.id` |
| `krok` | text | yes |  |  |
| `autor` | text | no |  |  |
| `tresc` | text | no |  |  |
| `utworzono` | timestamp without time zone | no |  |  |
| `edytowano` | timestamp without time zone | yes |  |  |
| `usunieto` | timestamp without time zone | yes |  |  |
| `usunal` | text | yes |  |  |

#### `app.zdarzenie` (table)

Business events, append-only. Step status is derived from them. Times are demo-clock Warsaw time.

*Append-only (update, delete and truncate are refused).*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `projekt_id` | bigint | no |  | → `app.projekt.id` |
| `typ` | text | no |  |  |
| `krok` | text | yes |  |  |
| `aktor` | text | no |  |  |
| `dane` | jsonb | no | '{}'::jsonb |  |
| `czas` | timestamp without time zone | no |  |  |

#### `app.ustawienia` (table)

Settings: `zegar_demo` (the demo date that counts as today), `inactivity_days`.

*Audited.*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `klucz` | text | no |  | PK |
| `wartosc` | text | no |  |  |

#### `app.projekt_stan` (table)

Derived cache of each project's current step, written by the app after every event. Read it, never write it.

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `projekt_id` | bigint | no |  | PK → `app.projekt.id` |
| `krok` | text | yes |  |  |
| `krok_nazwa` | text | yes |  |  |
| `rola` | text | yes |  |  |
| `czeka_na` | text | yes |  |  |
| `czeka_od` | timestamp without time zone | yes |  |  |
| `zakonczony` | boolean | no |  |  |
| `odswiezono` | timestamp without time zone | no | now() |  |

#### `app.v_projekt_status` (view)

One row per live project: current step, waiting on, days waiting, last activity, Kanban column and flag. Column names are stable.

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `kod` | text |  |  |  |
| `nazwa` | text |  |  |  |
| `szablon` | text |  |  |  |
| `krok` | text |  |  |  |
| `krok_nazwa` | text |  |  |  |
| `rola` | text |  |  |  |
| `czeka_na` | text |  |  |  |
| `czeka_od` | timestamp without time zone |  |  |  |
| `dni_oczekiwania` | integer |  |  |  |
| `ostatnia_aktywnosc` | timestamp without time zone |  |  |  |
| `dni_bez_aktywnosci` | integer |  |  |  |
| `zablokowany_powod` | text |  |  |  |
| `kolumna` | text |  |  |  |
| `flaga` | text |  |  |  |

#### `app.v_lokal_projektu` (view)

One row per lokal in a project's scope, with measurements, readiness and owner contact. Column names are stable.

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `projekt_kod` | text |  |  |  |
| `numer_lokalu` | integer |  |  |  |
| `klatka` | integer |  |  |  |
| `pion` | integer |  |  |  |
| `pietro` | integer |  |  |  |
| `dotyczy` | boolean |  |  |  |
| `m2_ewidencja` | numeric(6,2) |  |  |  |
| `m2_obmiar` | numeric(6,2) |  |  |  |
| `gotowosc` | text |  |  |  |
| `gotowosc_opis` | text |  |  |  |
| `wlasciciel` | text |  |  |  |
| `email` | text |  |  |  |
| `telefon` | text |  |  |  |
| `lokal_id` | integer |  |  |  |
| `wlasciciel_id` | integer |  |  |  |

### Schema `audit`

#### `audit.zmiana` (table)

Every insert, update and delete in crm and app: old and new row, actor, reason. Append-only; not readable by integration roles.

*Append-only (update, delete and truncate are refused).*

| Column | Type | Null | Default | Key / reference |
|---|---|---|---|---|
| `id` | bigint | no | identity | PK |
| `schemat` | text | no |  |  |
| `tabela` | text | no |  |  |
| `operacja` | text | no |  |  |
| `klucz` | jsonb | yes |  |  |
| `stare` | jsonb | yes |  |  |
| `nowe` | jsonb | yes |  |  |
| `aktor` | text | no |  |  |
| `powod` | text | yes |  |  |
| `czas` | timestamp with time zone | no | now() |  |

### Event types (`app.zdarzenie.typ`)

| Type | Meaning | Keys in `dane` |
|---|---|---|
| `notatka_dodana` / `notatka_edytowana` / `notatka_usunieta` | a note was added, edited or soft-deleted | `notatka_id` |
| `plik_dodany` / `plik_usuniety` | a file was attached or soft-deleted | `plik_id`, `nazwa` |
| `wymaganie_odhaczone` | a checklist item of a step was ticked or unticked | `pozycja` (0-based), `zrobione` |
| `krok_oznaczony` | a person marked the step (`krok`) done | `notatka` (optional) |
| `krok_pominiety` | a person skipped the step as not applicable | `powod` |
| `krok_cofniety` | a person undid a done or skipped step | `powod` |
| `stan_potwierdzony` | the inactivity flag was cleared („Potwierdź stan”) | `notatka` (optional) |
| `projekt_zablokowany` / `projekt_odblokowany` | the project was blocked or unblocked | `powod` / `notatka` |
| `projekt_edytowany` | project metadata changed | `pola` (changed field names) |
| `projekt_usuniety` | the administrator soft-deleted the project | none |
| `kontakt_zmieniony` | an owner's email or phone changed | `wlasciciel_id`, `pola` |
| <the step's `konczy` event> | the step is done (see the template tables below) | varies; `zrodlo` when created by „Nowy projekt” |

### Process templates

Templates live in the repository, not in the database. A project's `szablon` names one.

#### `malowanie_klatek`: Malowanie klatek schodowych (Stairwell painting)

File: `proces/malowanie_klatek.yaml`. `Shown` is the number the app displays; events and `projekt_stan.krok` carry the stable `Id`.

| Shown | Id | Stage | Step | Role | Panel | Completing event | Optional |
|---|---|---|---|---|---|---|---|
| 1.1 | `1.1` | Wybór wykonawcy | Zatwierdź remont (plan gospodarczy) | zarzad | decyzja | `uchwala_zarejestrowana` |  |
| 1.2 | `1.2` | Wybór wykonawcy | Utwórz projekt (zakres - klatki) | administrator | zakres | `projekt_utworzony` |  |
| 1.3 | `1.3` | Wybór wykonawcy | Wyślij zapytania ofertowe | administrator | zapytania | `zapytania_wyslane` |  |
| 1.4 | `1.4` | Wybór wykonawcy | Porównaj oferty | administrator | oferty | `porownanie_wyslane_zarzadowi` |  |
| 1.5 | `1.5` | Wybór wykonawcy | Wybierz wykonawcę | zarzad | decyzja | `wykonawca_wybrany` |  |
| 2.1 | `2.1` | Umowa | Przygotuj i uzgodnij umowę | administrator | generic | `umowa_uzgodniona` |  |
| 3.1 | `3.1` | Podpisy | Zbierz podpisy | administrator | podpisy | `podpisy_komplet` |  |
| 3.2 | `3.2` | Podpisy | Dołącz podpisaną umowę | administrator | generic | `umowy_dolaczone` |  |
| 4.1 | `4.1` | Przygotowanie | Zawiadom mieszkańców (T-7) | administrator | zawiadomienia | `zawiadomienia_wyslane` |  |
| 4.2 | `4.2` | Przygotowanie | Przekaż plac budowy | administrator | generic | `plac_przekazany` |  |
| 5.1 | `5.1` | Realizacja i odbiór | Malowanie | wykonawca | generic | none (done when a later step is done) |  |
| 5.2 | `5.2` | Realizacja i odbiór | Odbierz roboty (protokół per klatka) | administrator | generic | `odbior_potwierdzony` |  |
| 6.1 | `6.1` | Rozliczenie | Zarejestruj i sprawdź fakturę | administrator | faktury | `faktury_sprawdzone` |  |
| 6.2 | `6.2` | Rozliczenie | Zapłać fakturę z funduszu remontowego | ksiegowosc | generic | `faktury_zaplacone` |  |

#### `remont_balkonow`: Remont płyt balkonowych (Balcony slab renovation)

File: `proces/remont_balkonow.yaml`. `Shown` is the number the app displays; events and `projekt_stan.krok` carry the stable `Id`.

| Shown | Id | Stage | Step | Role | Panel | Completing event | Optional |
|---|---|---|---|---|---|---|---|
| 1.1 | `1.1` | Wybór wykonawcy | Zatwierdź remont (uchwała) | zarzad | decyzja | `uchwala_zarejestrowana` |  |
| 1.2 | `1.2` | Wybór wykonawcy | Utwórz projekt z rejestru | administrator | zakres | `projekt_utworzony` |  |
| 1.3 | `1.3` | Wybór wykonawcy | Wyślij zapytania ofertowe | administrator | zapytania | `zapytania_wyslane` |  |
| 1.4 | `1.4` | Wybór wykonawcy | Porównaj oferty | administrator | oferty | `porownanie_wyslane_zarzadowi` |  |
| 1.5 | `1.5` | Wybór wykonawcy | Wybierz wykonawcę | zarzad | decyzja | `wykonawca_wybrany` |  |
| 2.1 | `7.1` | Wybór inspektora | Wyślij zapytania do inspektorów | administrator | zapytania | `zapytania_inspektor_wyslane` | yes |
| 2.2 | `7.2` | Wybór inspektora | Porównaj oferty inspektorów | administrator | oferty | `porownanie_inspektor_wyslane` | yes |
| 2.3 | `7.3` | Wybór inspektora | Wybierz inspektora | zarzad | decyzja | `inspektor_wybrany` | yes |
| 3.1 | `2.1` | Umowa | Przygotuj aneks (lokale, m², ceny) | administrator | aneks | `aneks_wygenerowany` |  |
| 3.2 | `2.2` | Umowa | Uzgodnij umowę z zarządem | administrator | generic | `umowa_uzgodniona` |  |
| 4.1 | `3.1` | Podpisy | Zbierz podpisy pod umowami | administrator | podpisy | `podpisy_komplet` |  |
| 4.2 | `3.2` | Podpisy | Dołącz podpisane umowy | administrator | generic | `umowy_dolaczone` |  |
| 5.1 | `4.1` | Przygotowanie | Zawiadom właścicieli (T-14, T-7) | administrator | zawiadomienia | `zawiadomienia_wyslane` |  |
| 5.2 | `4.2` | Przygotowanie | Przygotowanie balkonów | mieszkancy | generic | none (done when a later step is done) |  |
| 5.3 | `4.3` | Przygotowanie | Sprawdź balkony przed startem | wykonawca | gotowosc | `gotowosc_sprawdzona` |  |
| 5.4 | `4.4` | Przygotowanie | Usuń przeszkody z właścicielami | administrator | gotowosc | `przeszkody_usuniete` |  |
| 5.5 | `4.5` | Przygotowanie | Przekaż plac budowy | administrator | generic | `plac_przekazany` |  |
| 6.1 | `5.1` | Realizacja i odbiór | Remont | wykonawca | generic | none (done when a later step is done) |  |
| 6.2 | `5.2` | Realizacja i odbiór | Odbierz roboty (obmiar per pion) | administrator | obmiar | `obmiar_potwierdzony` |  |
| 7.1 | `6.1` | Rozliczenie | Zarejestruj i sprawdź faktury | administrator | faktury | `faktury_sprawdzone` |  |
| 7.2 | `6.2` | Rozliczenie | Oblicz rozdzielnik | administrator | rozdzielnik | `rozdzielnik_obliczony` |  |
| 7.3 | `6.3` | Rozliczenie | Zatwierdź rozdzielnik (cztery oczy) | zatwierdzajacy | rozdzielnik | `rozdzielnik_zatwierdzony` |  |
| 7.4 | `6.4` | Rozliczenie | Przekaż obciążenia do księgowości | administrator | ksiegowosc | `rozdzielnik_wyslany` |  |
| 7.5 | `6.5` | Rozliczenie | Zapłać faktury | ksiegowosc | generic | `faktury_zaplacone` |  |
