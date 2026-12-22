"""Projects and steps (APP_SPEC 5.2, 5.3, 6): database reads and writes.

Every write runs in one db.tx() with the acting user's login (audit) and pairs with an
app.zdarzenie row (events.log_event). Status rules come from app.rules.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app import db, events, presets, rules

MAX_FILE_BYTES = 25 * 1024 * 1024
STEP_COLS = ("id, projekt_id, etap_nr, etap_nazwa, nr, nazwa, opis, wskazowki, bloki, dane, tor, kto, "
             "kolejnosc, opcjonalny, status, wlasciciel_id, termin, rozpoczeto, zakonczono, komentarz")


class ActionError(ValueError):
    """A step or project action the rules refuse; the message is shown to the user (Polish)."""


# --- reading -------------------------------------------------------------------------------

def users() -> list[dict[str, Any]]:
    return db.rows("SELECT id, login, imie_nazwisko, administrator_id FROM app.uzytkownik ORDER BY id")


def names_by_login() -> dict[str, str]:
    return {u["login"]: u["imie_nazwisko"] for u in users()}


def to_rule(s: dict[str, Any]) -> rules.Step:
    return rules.Step(id=s["id"], kolejnosc=s["kolejnosc"], status=s["status"], etap_nr=s["etap_nr"],
                      tor=s["tor"], wlasciciel_id=s["wlasciciel_id"], termin=s["termin"],
                      opcjonalny=s["opcjonalny"])


def clock() -> tuple[date, int]:
    """(demo today, inactivity days)."""
    with db.connection() as conn:
        return events.demo_today(conn), int(events.setting(conn, "inactivity_days", "5"))


def _steps(conn: psycopg.Connection[Any], pid: int) -> list[dict[str, Any]]:
    return conn.execute(
        f"SELECT {STEP_COLS} FROM app.krok_projektu WHERE projekt_id = %s AND usunieto IS NULL "
        "ORDER BY etap_nr, kolejnosc, id", (pid,)).fetchall()


def _project_column(conn: psycopg.Connection[Any], p: dict[str, Any], steps: list[dict[str, Any]],
                    today: date, n: int) -> rules.Column:
    last = conn.execute("SELECT max(czas) AS t FROM app.zdarzenie WHERE projekt_id = %s", (p["id"],)).fetchone()["t"]
    return rules.kanban_column([to_rule(s) for s in steps], blocked=p["zablokowany"],
                               block_reason=p["zablokowany_powod"], last_event=last, today=today, inactivity_days=n)


PROJECT_SQL = """
    SELECT p.*, u.imie_nazwisko AS wlasciciel, w.nazwa AS wspolnota, w.kod AS wspolnota_kod,
           b.ulica || ' ' || b.numer AS budynek
    FROM app.projekt p
    JOIN app.uzytkownik u ON u.id = p.wlasciciel_id
    JOIN crm.wspolnota w  ON w.id = p.wspolnota_id
    JOIN crm.budynek b    ON b.id = p.budynek_id
    WHERE p.usunieto IS NULL
"""


def board() -> dict[str, list[dict[str, Any]]]:
    """APP_SPEC 5.2: every live project in its derived column."""
    columns: dict[str, list[dict[str, Any]]] = {c: [] for c in rules.COLUMNS}
    with db.connection() as conn:
        today, n = events.demo_today(conn), int(events.setting(conn, "inactivity_days", "5"))
        projects = conn.execute(PROJECT_SQL + " ORDER BY p.kod").fetchall()
        all_steps = conn.execute(
            f"SELECT {STEP_COLS} FROM app.krok_projektu WHERE usunieto IS NULL ORDER BY etap_nr, kolejnosc").fetchall()
        by_project: dict[int, list[dict[str, Any]]] = {}
        for s in all_steps:
            by_project.setdefault(s["projekt_id"], []).append(s)
        for p in projects:
            steps = by_project.get(p["id"], [])
            col = _project_column(conn, p, steps, today, n)
            done, total = rules.progress([to_rule(s) for s in steps])
            columns[col.name].append({**p, "kolumna": col.name, "uwaga": col.note, "zrobione": done, "razem": total})
    return columns


def project_view(pid: int, etap: int | None = None, krok: int | None = None) -> dict[str, Any] | None:
    """APP_SPEC 5.3: the project, its six stages and the selected step with its panel data."""
    with db.connection() as conn:
        p = conn.execute(PROJECT_SQL + " AND p.id = %s", (pid,)).fetchone()
        if p is None:
            return None
        today, n = events.demo_today(conn), int(events.setting(conn, "inactivity_days", "5"))
        steps = _steps(conn, pid)
        col = _project_column(conn, p, steps, today, n)
        stages = []
        for nr, nazwa in stage_names(p, steps):
            st = [s for s in steps if s["etap_nr"] == nr]
            for i, s in enumerate(st, start=1):
                s["numer"] = f"{nr}.{i}"
                s["po_terminie"] = rules.overdue(to_rule(s), today)
                s["mozna_usunac"] = rules.can_delete(to_rule(s))
            rs = [to_rule(s) for s in st]
            done, total = rules.progress(rs)
            stages.append({"nr": nr, "nazwa": nazwa, "kroki": st, "status": rules.stage_status(rs),
                           "po_terminie": rules.stage_overdue(rs, today), "zrobione": done, "razem": total})
        if etap is None and krok is not None:
            etap = next((s["etap_nr"] for s in steps if s["id"] == krok), None)
        if etap is None:
            etap = next((st["nr"] for st in stages if any(not rules.is_done(to_rule(s)) for s in st["kroki"])), 1)
        stage = next(st for st in stages if st["nr"] == etap)
        step = next((s for s in stage["kroki"] if s["id"] == krok), None)
        if step is None:
            step = next((s for s in stage["kroki"] if not rules.is_done(to_rule(s))), None) or \
                (stage["kroki"][0] if stage["kroki"] else None)
        detail: dict[str, Any] = {}
        if step is not None:
            rs = to_rule(step)
            detail = {
                "komentarze": conn.execute(
                    "SELECT id, autor, tresc, utworzono FROM app.notatka WHERE krok = %s AND usunieto IS NULL "
                    "ORDER BY utworzono DESC, id DESC", (str(step["id"]),)).fetchall(),
                "pliki": conn.execute(
                    "SELECT id, nazwa, typ_mime, rozmiar, dodal, dodano FROM app.plik WHERE krok = %s "
                    "AND usunieto IS NULL ORDER BY dodano DESC, id DESC", (str(step["id"]),)).fetchall(),
                "historia": conn.execute(
                    "SELECT czas, typ, aktor, dane FROM app.zdarzenie WHERE krok = %s ORDER BY czas DESC, id DESC",
                    (str(step["id"]),)).fetchall(),
                "mozna_zakonczyc": rules.can_finish(rs), "mozna_pominac": rules.can_skip(rs),
                "mozna_cofnac": rules.can_undo(rs),
            }
        tracks = sorted({s["tor"] for s in steps if s["tor"]})
        done, total = rules.progress([to_rule(s) for s in steps])
    return {"projekt": p, "kolumna": col, "etapy": stages, "etap": stage, "krok": step, "szczegoly": detail,
            "tory": tracks, "zrobione": done, "razem": total, "dzis": today}


def stage_names(p: dict[str, Any], steps: list[dict[str, Any]]) -> list[tuple[int, str]]:
    """(nr, name) of the project's stages: from its template, plus any stage a step names."""
    names = dict(enumerate(p.get("etapy") or presets.DEFAULT_STAGES, start=1))
    for s in steps:
        names.setdefault(s["etap_nr"], s["etap_nazwa"])
    return sorted(names.items())


def get_file(fid: int) -> dict[str, Any] | None:
    return db.row("SELECT nazwa, typ_mime, dane FROM app.plik WHERE id = %s AND usunieto IS NULL", (fid,))


def owner_change_steps(pid: int) -> tuple[int, int]:
    """(current owner id, number of steps that have that owner)."""
    p = db.row("SELECT wlasciciel_id FROM app.projekt WHERE id = %s", (pid,))
    if p is None:
        raise ActionError("Nie ma takiego projektu.")
    n = db.row("SELECT count(*) AS n FROM app.krok_projektu WHERE projekt_id = %s AND usunieto IS NULL "
               "AND wlasciciel_id = %s", (pid, p["wlasciciel_id"]))["n"]
    return p["wlasciciel_id"], n


# --- creating a project ------------------------------------------------------------------

def piony_text(piony: list[int]) -> str:
    piony = sorted(set(piony))
    if len(piony) == 1:
        return f"pion {piony[0]}"
    if piony == list(range(piony[0], piony[-1] + 1)):
        return f"piony {piony[0]}–{piony[-1]}"
    return "piony " + ", ".join(map(str, piony))


def short_name(wspolnota: str) -> str:
    return wspolnota.replace("Wspólnota Mieszkaniowa", "WM")


def create_project(aktor: str, *, wspolnota_id: int, budynek_id: int, piony: list[int], owner_id: int,
                   start_plan: date | None, szablon: str, czas: datetime | None = None,
                   cala_wspolnota: bool = False) -> int:
    """APP_SPEC 5.2, 6.4, 6.5: the project, its lokale from the register and the template's steps.
    A whole-wspólnota project (an uchwała) covers every lokal of every building of the wspólnota."""
    preset = None if szablon == presets.WLASNY else presets.get(szablon)
    if szablon != presets.WLASNY and preset is None:
        raise ActionError("Wybierz preset albo projekt własny.")
    cala = bool(preset and preset.cala_wspolnota) or cala_wspolnota
    if not piony and not cala:
        raise ActionError("Wybierz co najmniej jeden pion albo wszystkie lokale wspólnoty.")
    with db.tx(aktor, "Nowy projekt") as conn:
        w = conn.execute("SELECT id, kod, nazwa, administrator_id FROM crm.wspolnota WHERE id = %s",
                         (wspolnota_id,)).fetchone()
        b = conn.execute("SELECT id FROM crm.budynek WHERE id = %s AND wspolnota_id = %s",
                         (budynek_id, wspolnota_id)).fetchone()
        owner = conn.execute("SELECT id, administrator_id FROM app.uzytkownik WHERE id = %s", (owner_id,)).fetchone()
        if w is None or b is None or owner is None:
            raise ActionError("Wspólnota, budynek albo właściciel nie istnieje.")
        known = {r["pion"] for r in conn.execute(
            "SELECT DISTINCT l.pion FROM crm.lokal l JOIN crm.klatka k ON k.id = l.klatka_id WHERE k.budynek_id = %s",
            (budynek_id,)).fetchall()}
        if not cala and not set(piony) <= known:
            raise ActionError("Wybrane piony nie należą do budynku.")
        now = czas or events.demo_now(conn)   # czas: the demo seed backdates projects
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('app.projekt.kod'))")  # one code at a time
        year = (start_plan or now.date()).year
        prefix = f"PRJ-{w['kod'].split('-')[-1]}-{year}-"
        seq = conn.execute("SELECT count(*) AS n FROM app.projekt WHERE kod LIKE %s", (prefix + "%",)).fetchone()["n"] + 1
        label = preset.nazwa_projektu if preset else "Projekt własny"
        name = f"{label} – {short_name(w['nazwa'])}" + ("" if cala else f", {piony_text(piony)}")
        zakres = {"poziom": "wspolnota"} if cala else {"poziom": "pion", "wartosci": sorted(set(piony))}
        pid = conn.execute(
            "INSERT INTO app.projekt (kod, nazwa, szablon, wspolnota_id, budynek_id, administrator_id, zakres, "
            "start_plan, utworzono, wlasciciel_id, udzial_wlascicieli_proc, etapy) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (f"{prefix}{seq:02d}", name, szablon, wspolnota_id, budynek_id,
             owner["administrator_id"] or w["administrator_id"], Jsonb(zakres), start_plan, now, owner_id,
             preset.udzial_wlascicieli_proc if preset else None,
             Jsonb(list(preset.etapy if preset else presets.DEFAULT_STAGES))),
        ).fetchone()["id"]
        if cala:  # every lokal of the wspólnota counts (votes by udział)
            conn.execute(
                "INSERT INTO app.projekt_lokal (projekt_id, lokal_id, dotyczy, m2_ewidencja, gotowosc) "
                "SELECT %s, l.id, true, l.powierzchnia_balkonow_m2, 'nie dotyczy' FROM crm.lokal l "
                "JOIN crm.klatka k ON k.id = l.klatka_id JOIN crm.budynek b ON b.id = k.budynek_id "
                "WHERE b.wspolnota_id = %s", (pid, wspolnota_id))
        else:
            conn.execute(
                "INSERT INTO app.projekt_lokal (projekt_id, lokal_id, dotyczy, m2_ewidencja, gotowosc) "
                "SELECT %s, l.id, l.liczba_balkonow > 0, l.powierzchnia_balkonow_m2, "
                "       CASE WHEN l.liczba_balkonow > 0 THEN 'nie sprawdzono' ELSE 'nie dotyczy' END "
                "FROM crm.lokal l JOIN crm.klatka k ON k.id = l.klatka_id WHERE k.budynek_id = %s AND l.pion = ANY(%s)",
                (pid, budynek_id, sorted(set(piony))))
        for i, s in enumerate(preset.kroki if preset else (), start=1):
            conn.execute(
                "INSERT INTO app.krok_projektu (projekt_id, etap_nr, etap_nazwa, nr, nazwa, opis, wskazowki, bloki, "
                "tor, kto, kolejnosc, opcjonalny, wlasciciel_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (pid, s.etap_nr, s.etap_nazwa, s.nr, s.nazwa, s.opis, Jsonb(list(s.wskazowki)), Jsonb(s.bloki),
                 s.tor, s.kto, i * 10, s.opcjonalny, owner_id))
        events.log_event(conn, pid, "projekt_utworzony", aktor,
                         dane={"szablon": szablon, "kroki": len(preset.kroki) if preset else 0}, czas=now)
    return pid


# --- step actions --------------------------------------------------------------------------

def _lock_step(conn: psycopg.Connection[Any], kid: int) -> dict[str, Any]:
    s = conn.execute(f"SELECT {STEP_COLS} FROM app.krok_projektu WHERE id = %s AND usunieto IS NULL FOR UPDATE",
                     (kid,)).fetchone()
    if s is None:
        raise ActionError("Nie ma takiego kroku.")
    return s


def _touch(conn: psycopg.Connection[Any], s: dict[str, Any], aktor: str) -> None:
    """APP_SPEC 6.1: a step goes w_toku at its first action."""
    if s["status"] == rules.NIE_ROZPOCZETY:
        conn.execute("UPDATE app.krok_projektu SET status = 'w_toku', rozpoczeto = %s WHERE id = %s",
                     (events.demo_now(conn), s["id"]))
        events.log_event(conn, s["projekt_id"], "krok_rozpoczety", aktor, krok=s["id"])


def start_step(aktor: str, kid: int) -> int:
    with db.tx(aktor, "Rozpocznij krok") as conn:
        s = _lock_step(conn, kid)
        _touch(conn, s, aktor)
    return s["projekt_id"]


def finish_step(aktor: str, kid: int, komentarz: str = "") -> int:
    with db.tx(aktor, "Zakończ krok") as conn:
        s = _lock_step(conn, kid)
        if not rules.can_finish(to_rule(s)):
            raise ActionError("Krok jest już zakończony.")
        now, note = events.demo_now(conn), komentarz.strip() or None
        conn.execute("UPDATE app.krok_projektu SET status = 'zakonczony', zakonczono = %s, "
                     "rozpoczeto = COALESCE(rozpoczeto, %s), komentarz = %s WHERE id = %s", (now, now, note, kid))
        events.log_event(conn, s["projekt_id"], "krok_zakonczony", aktor, krok=kid,
                         dane={"komentarz": note} if note else {}, czas=now)
    return s["projekt_id"]


def skip_step(aktor: str, kid: int, powod: str) -> int:
    with db.tx(aktor, "Pomiń krok") as conn:
        s = _lock_step(conn, kid)
        if not s["opcjonalny"]:
            raise ActionError("Pominąć można tylko krok opcjonalny.")
        if not rules.can_skip(to_rule(s)):
            raise ActionError("Krok jest już zakończony albo pominięty.")
        if not powod.strip():
            raise ActionError("Podaj powód pominięcia.")
        now = events.demo_now(conn)
        conn.execute("UPDATE app.krok_projektu SET status = 'pominiety', zakonczono = %s, komentarz = %s "
                     "WHERE id = %s", (now, powod.strip(), kid))
        events.log_event(conn, s["projekt_id"], "krok_pominiety", aktor, krok=kid, dane={"powod": powod.strip()}, czas=now)
    return s["projekt_id"]


def undo_step(aktor: str, kid: int) -> int:
    with db.tx(aktor, "Cofnij krok") as conn:
        s = _lock_step(conn, kid)
        if not rules.can_undo(to_rule(s)):
            raise ActionError("Cofnąć można tylko krok zakończony albo pominięty.")
        conn.execute("UPDATE app.krok_projektu SET status = 'w_toku', zakonczono = NULL, komentarz = NULL, "
                     "rozpoczeto = COALESCE(rozpoczeto, %s) WHERE id = %s", (events.demo_now(conn), kid))
        events.log_event(conn, s["projekt_id"], "krok_cofniety", aktor, krok=kid)
    return s["projekt_id"]


def set_step_owner(aktor: str, kid: int, owner_id: int) -> int:
    with db.tx(aktor, "Właściciel kroku") as conn:
        s = _lock_step(conn, kid)
        if conn.execute("SELECT 1 FROM app.uzytkownik WHERE id = %s", (owner_id,)).fetchone() is None:
            raise ActionError("Nie ma takiego użytkownika.")
        if owner_id != s["wlasciciel_id"]:
            conn.execute("UPDATE app.krok_projektu SET wlasciciel_id = %s WHERE id = %s", (owner_id, kid))
            events.log_event(conn, s["projekt_id"], "krok_wlasciciel", aktor, krok=kid,
                             dane={"z": s["wlasciciel_id"], "na": owner_id})
    return s["projekt_id"]


def set_step_due(aktor: str, kid: int, termin: date | None) -> int:
    with db.tx(aktor, "Termin kroku") as conn:
        s = _lock_step(conn, kid)
        if termin != s["termin"]:
            conn.execute("UPDATE app.krok_projektu SET termin = %s WHERE id = %s", (termin, kid))
            events.log_event(conn, s["projekt_id"], "krok_termin", aktor, krok=kid,
                             dane={"termin": termin.isoformat() if termin else None})
    return s["projekt_id"]


def add_comment(aktor: str, kid: int, tresc: str) -> int:
    if not tresc.strip():
        raise ActionError("Komentarz jest pusty.")
    with db.tx(aktor, "Komentarz") as conn:
        s = _lock_step(conn, kid)
        nid = conn.execute(
            "INSERT INTO app.notatka (projekt_id, krok, autor, tresc, utworzono) VALUES (%s, %s, %s, %s, %s) "
            "RETURNING id", (s["projekt_id"], str(kid), aktor, tresc.strip(), events.demo_now(conn))).fetchone()["id"]
        events.log_event(conn, s["projekt_id"], "notatka_dodana", aktor, krok=kid, dane={"notatka_id": nid})
        _touch(conn, s, aktor)
    return s["projekt_id"]


def add_file(aktor: str, kid: int, nazwa: str, typ_mime: str, dane: bytes) -> int:
    if not dane:
        raise ActionError("Plik jest pusty.")
    if len(dane) > MAX_FILE_BYTES:
        raise ActionError("Plik jest większy niż 25 MB.")
    with db.tx(aktor, "Plik") as conn:
        s = _lock_step(conn, kid)
        fid = conn.execute(
            "INSERT INTO app.plik (projekt_id, krok, nazwa, typ_mime, rozmiar, dane, dodal, dodano) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (s["projekt_id"], str(kid), nazwa, typ_mime or "application/octet-stream", len(dane), dane, aktor,
             events.demo_now(conn))).fetchone()["id"]
        events.log_event(conn, s["projekt_id"], "plik_dodany", aktor, krok=kid, dane={"plik_id": fid, "nazwa": nazwa})
        _touch(conn, s, aktor)
    return s["projekt_id"]


# --- editing steps (APP_SPEC 5.3) ---------------------------------------------------------

def _slot(conn: psycopg.Connection[Any], stage: list[dict[str, Any]], po_kroku: int | None) -> int:
    """kolejnosc for a new step after `po_kroku` (or at the end of the stage); spreads the stage if needed."""
    if po_kroku is None:
        return (stage[-1]["kolejnosc"] + 10) if stage else 10
    idx = next((i for i, s in enumerate(stage) if s["id"] == po_kroku), None)
    if idx is None:
        raise ActionError("Krok, po którym dodajesz, nie należy do tego etapu.")
    after = stage[idx]["kolejnosc"]
    nxt = stage[idx + 1]["kolejnosc"] if idx + 1 < len(stage) else after + 20
    if nxt - after < 2:  # no room: spread the stage out again
        for j, s in enumerate(stage):
            s["kolejnosc"] = (j + 1) * 100
            conn.execute("UPDATE app.krok_projektu SET kolejnosc = %s WHERE id = %s", (s["kolejnosc"], s["id"]))
        after, nxt = (idx + 1) * 100, (idx + 2) * 100
    return (after + nxt) // 2


def _project_for_update(conn: psycopg.Connection[Any], pid: int) -> dict[str, Any]:
    p = conn.execute("SELECT id, wlasciciel_id, etapy FROM app.projekt WHERE id = %s FOR UPDATE", (pid,)).fetchone()
    if p is None:
        raise ActionError("Nie ma takiego projektu.")
    return p


def add_step(aktor: str, pid: int, etap_nr: int, nazwa: str, *, po_kroku: int | None = None,
             tor: str | None = None, opcjonalny: bool = False, bloki: dict[str, Any] | None = None,
             opis: str | None = None, wskazowki: list[str] | None = None) -> int:
    """Add a step below another step of the stage, or at the end of the stage, with its blocks."""
    if not nazwa.strip():
        raise ActionError("Podaj nazwę kroku.")
    try:
        bloki = presets.check_blocks(bloki or {})
    except presets.PresetError as e:
        raise ActionError(f"Niepoprawne bloki kroku: {e}") from None
    with db.tx(aktor, "Dodaj krok") as conn:
        p = _project_for_update(conn, pid)
        steps = _steps(conn, pid)
        names = dict(stage_names(p, steps))
        if etap_nr not in names:
            raise ActionError("Nie ma takiego etapu.")
        kolejnosc = _slot(conn, [s for s in steps if s["etap_nr"] == etap_nr], po_kroku)
        kid = conn.execute(
            "INSERT INTO app.krok_projektu (projekt_id, etap_nr, etap_nazwa, nr, nazwa, opis, wskazowki, bloki, "
            "tor, kolejnosc, opcjonalny, wlasciciel_id) "
            "VALUES (%s, %s, %s, '+', %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (pid, etap_nr, names[etap_nr], nazwa.strip(), (opis or "").strip() or None,
             Jsonb([w.strip() for w in (wskazowki or []) if w.strip()]), Jsonb(bloki),
             (tor or "").strip() or None, kolejnosc, opcjonalny, p["wlasciciel_id"])).fetchone()["id"]
        events.log_event(conn, pid, "krok_dodany", aktor, krok=kid,
                         dane={"nazwa": nazwa.strip(), "bloki": sorted(bloki)})
    return kid


TRACK = "Wykonawca"  # the contractor track that "Dodaj wykonawcę" copies (docs/BLOCKS.md)


def track_copy_name(nazwa: str, letter: str) -> str:
    """'Zbierz oferty – wykonawca' -> 'Zbierz oferty – wykonawca B'; a name without the word gets the track."""
    return f"{nazwa} {letter}" if nazwa.rstrip().lower().endswith(("wykonawca", "wykonawcę")) \
        else f"{nazwa} – {TRACK} {letter}"


def add_contractor(aktor: str, pid: int) -> str:
    """Dodaj wykonawcę: copy the steps of the Wykonawca track as Wykonawca B, C, … Each copy follows the
    last contractor step of its stage, not started, with the same blocks and no field values."""
    with db.tx(aktor, "Dodaj wykonawcę") as conn:
        p = _project_for_update(conn, pid)
        steps = _steps(conn, pid)
        base = [s for s in steps if s["tor"] == TRACK]
        if not base:
            raise ActionError("Ten projekt nie ma toru Wykonawca do skopiowania.")
        used = {s["tor"] for s in steps if s["tor"]}
        letter = next(c for c in "BCDEFGHIJKLMNOPQRSTUVWXYZ" if f"{TRACK} {c}" not in used)
        tor = f"{TRACK} {letter}"
        added = []
        for etap_nr in sorted({s["etap_nr"] for s in base}):
            stage = [s for s in _steps(conn, pid) if s["etap_nr"] == etap_nr]
            after = [s for s in stage if (s["tor"] or "").startswith(TRACK)][-1]["id"]
            for s in [s for s in base if s["etap_nr"] == etap_nr]:
                kolejnosc = _slot(conn, stage, after)
                kid = conn.execute(
                    "INSERT INTO app.krok_projektu (projekt_id, etap_nr, etap_nazwa, nr, nazwa, opis, wskazowki, bloki, "
                    "tor, kto, kolejnosc, opcjonalny, wlasciciel_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                    (pid, etap_nr, s["etap_nazwa"], f"{s['nr']}{letter}", track_copy_name(s["nazwa"], letter), s["opis"],
                     Jsonb(s["wskazowki"] or []), Jsonb(s["bloki"] or {}), tor, s["kto"], kolejnosc, s["opcjonalny"],
                     p["wlasciciel_id"])).fetchone()["id"]
                stage = [s for s in _steps(conn, pid) if s["etap_nr"] == etap_nr]
                after = kid
                added.append(kid)
        events.log_event(conn, pid, "wykonawca_dodany", aktor, dane={"tor": tor, "kroki": len(added)})
    return tor


def delete_step(aktor: str, kid: int) -> int:
    with db.tx(aktor, "Usuń krok") as conn:
        s = _lock_step(conn, kid)
        if not rules.can_delete(to_rule(s)):
            raise ActionError("Rozpoczętego kroku nie można usunąć.")
        conn.execute("UPDATE app.krok_projektu SET usunieto = %s WHERE id = %s", (events.demo_now(conn), kid))
        events.log_event(conn, s["projekt_id"], "krok_usuniety", aktor, krok=kid, dane={"nazwa": s["nazwa"]})
    return s["projekt_id"]


def toggle_optional(aktor: str, kid: int) -> int:
    with db.tx(aktor, "Krok opcjonalny") as conn:
        s = _lock_step(conn, kid)
        if s["status"] == rules.POMINIETY:
            raise ActionError("Pominięty krok musi pozostać opcjonalny. Najpierw go cofnij.")
        conn.execute("UPDATE app.krok_projektu SET opcjonalny = NOT opcjonalny WHERE id = %s", (kid,))
        events.log_event(conn, s["projekt_id"], "krok_opcjonalny", aktor, krok=kid,
                         dane={"opcjonalny": not s["opcjonalny"]})
    return s["projekt_id"]


def edit_step(aktor: str, kid: int, nazwa: str, opis: str = "", wskazowki: list[str] | None = None) -> int:
    """Change a step's name, opis ("Cel kroku") and wskazówki ("Jak to zrobić"). Logs only what changed."""
    if not nazwa.strip():
        raise ActionError("Podaj nazwę kroku.")
    new = {"nazwa": nazwa.strip(), "opis": opis.strip() or None,
           "wskazowki": [w.strip() for w in (wskazowki or []) if w.strip()]}
    with db.tx(aktor, "Zmień krok") as conn:
        s = _lock_step(conn, kid)
        old = {"nazwa": s["nazwa"], "opis": s["opis"], "wskazowki": list(s["wskazowki"] or [])}
        zmiany = {k: {"z": old[k], "na": new[k]} for k in new if old[k] != new[k]}
        if not zmiany:
            return s["projekt_id"]
        conn.execute("UPDATE app.krok_projektu SET nazwa = %s, opis = %s, wskazowki = %s WHERE id = %s",
                     (new["nazwa"], new["opis"], Jsonb(new["wskazowki"]), kid))
        events.log_event(conn, s["projekt_id"], "krok_zmieniony", aktor, krok=kid, dane={"zmiany": zmiany})
    return s["projekt_id"]


# --- project actions -----------------------------------------------------------------------

def block(aktor: str, pid: int, powod: str) -> None:
    if not powod.strip():
        raise ActionError("Podaj powód blokady.")
    with db.tx(aktor, "Zablokuj projekt") as conn:
        now = events.demo_now(conn)
        conn.execute("UPDATE app.projekt SET zablokowany = true, zablokowany_powod = %s, zablokowany_od = %s "
                     "WHERE id = %s", (powod.strip(), now, pid))
        events.log_event(conn, pid, "projekt_zablokowany", aktor, dane={"powod": powod.strip()}, czas=now)


def unblock(aktor: str, pid: int) -> None:
    with db.tx(aktor, "Odblokuj projekt") as conn:
        conn.execute("UPDATE app.projekt SET zablokowany = false, zablokowany_powod = NULL, zablokowany_od = NULL "
                     "WHERE id = %s", (pid,))
        events.log_event(conn, pid, "projekt_odblokowany", aktor)


def change_project_owner(aktor: str, pid: int, new_owner: int, *, also_steps: bool) -> int:
    """APP_SPEC 6.4. Returns how many steps changed owner."""
    with db.tx(aktor, "Właściciel projektu") as conn:
        p = conn.execute("SELECT wlasciciel_id FROM app.projekt WHERE id = %s FOR UPDATE", (pid,)).fetchone()
        if p is None or conn.execute("SELECT 1 FROM app.uzytkownik WHERE id = %s", (new_owner,)).fetchone() is None:
            raise ActionError("Nie ma takiego projektu albo użytkownika.")
        old = p["wlasciciel_id"]
        if old == new_owner:
            return 0
        conn.execute("UPDATE app.projekt SET wlasciciel_id = %s WHERE id = %s", (new_owner, pid))
        changed = 0
        if also_steps:
            changed = conn.execute(
                "UPDATE app.krok_projektu SET wlasciciel_id = %s WHERE projekt_id = %s AND wlasciciel_id = %s "
                "AND usunieto IS NULL", (new_owner, pid, old)).rowcount
        events.log_event(conn, pid, "projekt_wlasciciel", aktor, dane={"z": old, "na": new_owner, "kroki": changed})
    return changed


# --- event descriptions (Historia) -------------------------------------------------------

def describe(e: dict[str, Any], names: dict[str, str], user_names: dict[int, str]) -> str:
    """A short Polish label for Historia. Never raises: unexpected event data falls back to the type."""
    try:
        return _describe(e, user_names)
    except Exception:
        return str(e.get("typ", "")).replace("_", " ").capitalize()


def _user(user_names: dict[int, str], value: Any) -> str:
    return user_names.get(value, "?") if isinstance(value, int) else (str(value) if value else "?")


STEP_FIELD_LABELS = {"nazwa": "nazwa", "opis": "cel kroku", "wskazowki": "jak to zrobić"}


def _describe_edit(zmiany: dict[str, Any]) -> str:
    """'Krok zmieniony: nazwa „A” → „B”, cel kroku'. The name shows before/after; long fields only by label."""
    parts = []
    for k, label in STEP_FIELD_LABELS.items():
        if k not in zmiany:
            continue
        if k == "nazwa":
            parts.append(f"nazwa „{zmiany[k].get('z', '')}” → „{zmiany[k].get('na', '')}”")
        else:
            parts.append(label)
    return "Krok zmieniony" + (": " + ", ".join(parts) if parts else "")


DEMO_MAILBOX = "skrzynka demo, bez sieci"   # the channel of mail in the simulated mailbox (app/mail.py)


def _in_brackets(*parts: str) -> str:
    shown = [p for p in parts if p]
    return f" ({', '.join(shown)})" if shown else ""


def _describe(e: dict[str, Any], user_names: dict[int, str]) -> str:
    d, t = e.get("dane") or {}, e["typ"]
    if not isinstance(d, dict):
        d = {}
    text = {
        "projekt_utworzony": "Projekt utworzony",
        "krok_rozpoczety": "Krok rozpoczęty",
        "krok_zakonczony": "Krok zakończony" + (f": {d['komentarz']}" if d.get("komentarz") else ""),
        "krok_pominiety": f"Krok pominięty: {d.get('powod', '')}",
        "krok_cofniety": "Krok cofnięty",
        "krok_wlasciciel": f"Właściciel kroku: {_user(user_names, d.get('na'))}",
        "krok_termin": (f"Termin: {date.fromisoformat(d['termin']).strftime('%d.%m.%Y')}" if d.get("termin")
                        else "Termin usunięty"),
        "notatka_dodana": "Komentarz dodany",
        "plik_dodany": f"Plik dodany: {d.get('nazwa', '')}",
        "krok_dodany": f"Krok dodany: {d.get('nazwa', '')}",
        "krok_usuniety": f"Krok usunięty: {d.get('nazwa', '')}",
        "krok_zmieniony": _describe_edit(d.get("zmiany") or {}),
        "wykonawca_dodany": f"Dodano tor {d.get('tor', '')} ({d.get('kroki', 0)} kroków)",
        "pola_zapisane": "Pola kroku zapisane: " + ", ".join(d.get("pola") or []),
        "podpis_otrzymany": f"Podpisany egzemplarz: {d.get('strona', '')}",
        "podpis_osobiscie": f"Podpisano osobiście: {d.get('data', '')}, {d.get('miejsce', '')}".rstrip(", "),
        "glos_zapisany": f"Głos lokalu {d.get('lokal', '')}: {d.get('na') or 'brak'}",
        "m2_przyjete_zapisane": "Metraże przyjęte zapisane",
        "krok_opcjonalny": "Krok oznaczony jako opcjonalny" if d.get("opcjonalny") else "Krok oznaczony jako wymagany",
        "projekt_zablokowany": f"Projekt zablokowany: {d.get('powod', '')}",
        "projekt_odblokowany": "Projekt odblokowany",
        "projekt_wlasciciel": f"Właściciel projektu: {_user(user_names, d.get('na'))}",
        "email_wyslany": "E-mail wysłany" + _in_brackets(
            f"{d['adresaci']} adresatów" if d.get("adresaci") else "",
            DEMO_MAILBOX if d.get("kanal") == "demo" else ""),
        "szkic_utworzony": "Szkic przygotowany",
        "szkic_zapisany": "Szkic zapisany",
        "szkic_odrzucony": "Szkic odrzucony",
        "gotowosc_zmieniona": f"Gotowość lokalu {d.get('lokal', '')}: {d.get('z', '')} → {d.get('na', '')}",
        "terminy_zmienione": "Terminy robót zmienione",
        "oferta_przypisana": f"Oferta przypisana: {d.get('firma', '')}".rstrip(": "),
        "oferta_wybrana": f"Wybrana oferta: {d.get('firma', '')}".rstrip(": "),
        "projekt_edytowany": "Dane projektu zmienione",
        "zakres_potwierdzony": "Zakres i koszt potwierdzone",
        "zakres_zmieniony": "Zakres pionów zmieniony",
        "m2_uzgodnione": "Metraże uzgodnione z zarządem",
        "odbior_zapisany": "Metraże przyjęte zapisane",
        "zalacznik_zapisany": "Załącznik nr 1 zapisany",
        "umowa_utworzona": "Umowa utworzona",
        "faktura_wczytana": f"Faktura wczytana: {d.get('numer', '')}".rstrip(": "),
        "faktura_dzielona": "Zmieniono podział faktury z właścicielami",
        "rozdzielnik_obliczony": "Rozdzielnik obliczony",
        "rozdzielnik_zatwierdzony": "Rozdzielnik zatwierdzony",
        "rozdzielnik_wyslany": "Rozdzielnik przekazany do księgowości" + (f": {d['do']}" if d.get("do") else "")
        + _in_brackets(f"{len(d['pliki'])} pliki" if d.get("pliki") else "",
                       DEMO_MAILBOX if d.get("kanal") == "demo" else ""),
        "dane_podglad": "Podgląd danych",
        "ustawienia_zmienione": "Ustawienia zmienione",
        "skrzynka_sprawdzona": "Skrzynka sprawdzona" + _in_brackets(
            DEMO_MAILBOX if d.get("kanal") == "demo" else ""),
        "demo_zresetowane": "Demo zresetowane",
        "projekt_usuniety": "Projekt usunięty",
        "ai_wywolanie": f"AI: {d.get('akcja', '')}" + (" (z pamięci)" if d.get("z_pamieci") else ""),
        "ai_wynik": {"accepted": "Szkic AI przyjęty", "edited": "Szkic AI edytowany",
                     "rejected": "Szkic AI odrzucony"}.get(d.get("wynik") or d.get("outcome"), "Szkic AI"),
    }.get(t, t.replace("_", " ").capitalize())
    return text
