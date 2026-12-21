"""The seven demo projects (APP_SPEC 12, 14), seeded after the reset on the demo clock.

Spread over the four Kanban columns:
- P1 demo project, Lipowa 14 piony 3-5, preset with inspector: 1.1 done six days ago, so the
  board shows it in Zablokowane with "brak ruchu 6 dni"; beats 3-4 move it to W toku (PLAN 5.3).
- P2 Jaśminowa 8 piony 1-5, stage 4: readiness answers for 15 lokale (9 gotowy, 3 without an
  answer, 2 przeszkoda, 1 odmowa); the notice step is open for beat 6.
- P3 Grabowa 27 piony 1-2, stage 6: contracts, accepted m² (one lokal differs) and both KSeF
  invoices loaded, the contractor's shared with owners: ready for the rozdzielnik (beat 7).
- P4 Sasanki 3, finished; P5 Lipowa 16, not started; P6 Grabowa 29, stage 2 in progress;
  P7 Sasanki 5, blocked by hand with a reason.
History events are backdated; the latest ones stay within the inactivity window, except P1's.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from app import config, db, events, ksef, projects

Log = Callable[[str], None]
DOCS = config.ROOT / "demo" / "dokumenty"
REASON = "Dane demo"


def at(day: date, hour: int = 10, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute))


def _steps(pid: int) -> list[dict[str, Any]]:
    return db.rows("SELECT id, nr, nazwa, etap_nr, opcjonalny, status FROM app.krok_projektu "
                   "WHERE projekt_id = %s AND usunieto IS NULL ORDER BY etap_nr, kolejnosc", (pid,))


def _finish(conn: Any, pid: int, kid: int, aktor: str, when: datetime, komentarz: str | None = None) -> None:
    start = when - timedelta(hours=3)
    conn.execute("UPDATE app.krok_projektu SET status = 'zakonczony', rozpoczeto = %s, zakonczono = %s, komentarz = %s "
                 "WHERE id = %s", (start, when, komentarz, kid))
    events.log_event(conn, pid, "krok_rozpoczety", aktor, krok=kid, czas=start)
    events.log_event(conn, pid, "krok_zakonczony", aktor, krok=kid, dane={"komentarz": komentarz} if komentarz else {},
                     czas=when)


def _skip(conn: Any, pid: int, kid: int, aktor: str, when: datetime, powod: str) -> None:
    conn.execute("UPDATE app.krok_projektu SET status = 'pominiety', zakonczono = %s, komentarz = %s WHERE id = %s",
                 (when, powod, kid))
    events.log_event(conn, pid, "krok_pominiety", aktor, krok=kid, dane={"powod": powod}, czas=when)


def _start(conn: Any, pid: int, kid: int, aktor: str, when: datetime) -> None:
    conn.execute("UPDATE app.krok_projektu SET status = 'w_toku', rozpoczeto = %s WHERE id = %s", (when, kid))
    events.log_event(conn, pid, "krok_rozpoczety", aktor, krok=kid, czas=when)


def _complete_stages(conn: Any, pid: int, aktor: str, stages: set[int], first: date, last: date,
                     skip_reason: str = "Nie dotyczy tego projektu") -> None:
    """Finish (or skip, if optional) every step of the given stages, spread from first to last."""
    todo = [s for s in _steps(pid) if s["etap_nr"] in stages]
    span = max((last - first).days, 1)
    for i, s in enumerate(todo):
        day = first + timedelta(days=round(span * i / max(len(todo) - 1, 1)))
        if s["opcjonalny"]:
            _skip(conn, pid, s["id"], aktor, at(day, 11), skip_reason)
        else:
            _finish(conn, pid, s["id"], aktor, at(day, 12))


def _uchwala(conn: Any, pid: int, nr: str, day: date) -> None:
    conn.execute("UPDATE app.projekt SET uchwala_nr = %s, uchwala_data = %s WHERE id = %s", (nr, day, pid))


def _create(login: str, ids: dict[str, int], *, wspolnota: int, budynek: int, piony: list[int], szablon: str,
            start: date | None, created: datetime) -> int:
    return projects.create_project(login, wspolnota_id=wspolnota, budynek_id=budynek, piony=piony,
                                   owner_id=ids[login], start_plan=start, szablon=szablon, czas=created)


def seed(log: Log = lambda _m: None) -> dict[str, int]:
    ids = {u["login"]: u["id"] for u in projects.users()}
    log("Projekty demo…")

    # P1: the demo project (beats 2-5, 8)
    p1 = _create("bolek", ids, wspolnota=1, budynek=1, piony=[3, 4, 5], szablon="remont_balkonow_z_inspektorem",
                 start=date(2027, 7, 1), created=at(date(2027, 5, 10), 9, 30))
    with db.tx("bolek", REASON) as conn:
        first = _steps(p1)[0]
        _uchwala(conn, p1, "4/2027", date(2027, 5, 6))
        _finish(conn, p1, first["id"], "bolek", at(date(2027, 5, 11), 10, 30),
                "Zarząd zgodził się e-mailem; uchwała nr 4/2027 z 6.05.2027.")

    # P2: stage 4 with readiness answers (beat 6)
    p2 = _create("bolek", ids, wspolnota=4, budynek=7, piony=[1, 2, 3, 4, 5], szablon="remont_balkonow_bez_inspektora",
                 start=date(2027, 6, 7), created=at(date(2027, 2, 2)))
    with db.tx("bolek", REASON) as conn:
        _uchwala(conn, p2, "2/2027", date(2027, 1, 26))
        _complete_stages(conn, p2, "bolek", {1, 2, 3}, date(2027, 2, 3), date(2027, 4, 28),
                         skip_reason="Metraże z oferty zgodne z rejestrem")
        st = {s["nr"]: s for s in _steps(p2)}
        _start(conn, p2, st["4.1"]["id"], "bolek", at(date(2027, 5, 10), 9))
        _start(conn, p2, st["4.2"]["id"], "bolek", at(date(2027, 5, 11), 9))
        lokale = conn.execute(
            "SELECT pl.lokal_id, v.numer_lokalu, v.email FROM app.projekt_lokal pl JOIN crm.v_lokal v ON v.lokal_id = pl.lokal_id "
            "WHERE pl.projekt_id = %s AND pl.dotyczy ORDER BY v.numer_lokalu", (p2,)).fetchall()
        plan = (["gotowy"] * 9 + ["nie sprawdzono"] * 3 + ["przeszkoda"] * 2 + ["odmowa"])
        order = [0, 12, 1, 9, 2, 3, 13, 4, 5, 10, 6, 14, 7, 11, 8]          # a natural-looking spread
        statuses = [plan[i] for i in order]
        channels = iter(["email"] * 6 + ["telefon"] * 2 + ["whatsapp"])
        notes = {"przeszkoda": iter(["Zabudowa balkonu – właściciel zdemontuje do 31.05.",
                                     "Antena satelitarna przykręcona do balustrady."]),
                 "odmowa": iter(["Właściciel nie zgadza się na remont – do decyzji zarządu i kancelarii."])}
        for i, (lok, status) in enumerate(zip(lokale, statuses, strict=True)):
            if status == "nie sprawdzono":
                continue
            kanal = next(channels) if status == "gotowy" else ("telefon" if not lok["email"] else "email")
            if kanal == "email" and not lok["email"]:
                kanal = "telefon"
            day = date(2027, 5, 11) + timedelta(days=i % 5)
            conn.execute("UPDATE app.projekt_lokal SET gotowosc = %s, gotowosc_kanal = %s, gotowosc_data = %s, "
                         "gotowosc_opis = %s WHERE projekt_id = %s AND lokal_id = %s",
                         (status, kanal, day, next(notes[status]) if status in notes else None, p2, lok["lokal_id"]))
            events.log_event(conn, p2, "gotowosc_zmieniona", "bolek", krok=st["4.2"]["id"],
                             dane={"lokal": lok["numer_lokalu"], "z": "nie sprawdzono", "na": status}, czas=at(day, 14))

    # P3: stage 6, ready for the rozdzielnik (beat 7)
    p3 = _create("bolek", ids, wspolnota=3, budynek=5, piony=[1, 2], szablon="remont_balkonow_z_inspektorem",
                 start=date(2027, 3, 15), created=at(date(2026, 11, 18)))
    from demo.make_documents import documents_data
    docs = documents_data()
    with db.tx("bolek", REASON) as conn:
        _uchwala(conn, p3, "11/2026", date(2026, 11, 12))
        _complete_stages(conn, p3, "bolek", {1, 2, 3, 4, 5}, date(2026, 11, 19), date(2027, 4, 29),
                         skip_reason="Metraże z oferty zgodne z rejestrem")
        conn.execute("UPDATE app.projekt_lokal SET m2_umowa = m2_ewidencja, m2_umowa_zrodlo = 'rejestr', "
                     "m2_obmiar = m2_ewidencja WHERE projekt_id = %s AND dotyczy", (p3,))
        changed = conn.execute(
            "SELECT pl.lokal_id, v.numer_lokalu FROM app.projekt_lokal pl JOIN crm.v_lokal v ON v.lokal_id = pl.lokal_id "
            "WHERE pl.projekt_id = %s AND pl.dotyczy AND v.pion = 2 AND v.pietro = 3", (p3,)).fetchone()
        conn.execute("UPDATE app.projekt_lokal SET m2_obmiar = m2_umowa - 0.40 WHERE projekt_id = %s AND lokal_id = %s",
                     (p3, changed["lokal_id"]))
        st = {s["nr"]: s for s in _steps(p3)}
        events.log_event(conn, p3, "odbior_zapisany", "bolek", krok=st["5.2"]["id"],
                         dane={"rozne": [changed["numer_lokalu"]]}, czas=at(date(2027, 4, 29), 15))
        contracts = []
        for c in docs["contracts"]:
            conn.execute("INSERT INTO app.umowa (projekt_id, kontrahent_id, numer, data, wartosc_netto, stawka_vat) "
                         "VALUES (%s, %s, %s, %s, %s, %s)",
                         (p3, c["kontrahent_id"], c["numer"], c["data"], c["wartosc_netto"], c["stawka_vat"]))
            contracts.append(c)
        for c in contracts:
            raw = (DOCS / c["for_invoice"]).read_bytes()
            inv = ksef.parse_invoice(raw)
            match = ksef.match_contract(inv, contracts)
            when = at(inv.issue_date + timedelta(days=4), 11)
            fid = conn.execute(
                "INSERT INTO app.plik (projekt_id, krok, nazwa, typ_mime, rozmiar, dane, dodal, dodano) "
                "VALUES (%s, %s, %s, 'application/xml', %s, %s, 'bolek', %s) RETURNING id",
                (p3, str(st["6.1"]["id"]), c["for_invoice"], len(raw), raw, when)).fetchone()["id"]
            row = inv.faktura_row()
            kontrola = {"dopasowana": match.matched, "umowa": (match.contract or {}).get("numer"),
                        "roznica": str(match.difference) if match.difference is not None else None,
                        "roznica_proc": str(match.difference_pct) if match.difference_pct is not None else None,
                        "flagi": list(match.flags)}
            cols = {**row, "projekt_id": p3, "kontrahent_id": c["kontrahent_id"], "plik_id": fid,
                    "kontrola": Jsonb(kontrola), "dzielona_z_wlascicielami": c["kontrahent_id"] == 4}
            if isinstance(cols.get("linie"), (list, dict)):
                cols["linie"] = Jsonb(cols["linie"])
            names = ", ".join(cols)
            conn.execute(f"INSERT INTO app.faktura ({names}) VALUES ({', '.join(['%s'] * len(cols))})", tuple(cols.values()))
            events.log_event(conn, p3, "faktura_wczytana", "bolek", krok=st["6.1"]["id"],
                             dane={"numer": inv.number, "plik_id": fid}, czas=when)
        _finish(conn, p3, st["6.1"]["id"], "bolek", at(date(2027, 5, 14), 12),
                "Faktury wczytane; faktura wykonawcy dzielona z właścicielami.")

    # P4: finished
    p4 = _create("lolek", ids, wspolnota=2, budynek=3, piony=[1, 2, 3], szablon="remont_balkonow_bez_inspektora",
                 start=date(2026, 9, 1), created=at(date(2026, 4, 14)))
    with db.tx("lolek", REASON) as conn:
        _uchwala(conn, p4, "3/2026", date(2026, 4, 8))
        _complete_stages(conn, p4, "lolek", {1, 2, 3, 4, 5, 6}, date(2026, 4, 15), date(2027, 4, 28))

    # P5: not started
    _create("lolek", ids, wspolnota=1, budynek=2, piony=[1, 2, 3, 4], szablon="remont_balkonow_dwoch_wykonawcow",
            start=date(2027, 9, 1), created=at(date(2027, 5, 14), 13))

    # P6: stage 2 in progress
    p6 = _create("admin", ids, wspolnota=3, budynek=6, piony=[5, 6, 7, 8], szablon="remont_balkonow_dwoch_wykonawcow",
                 start=date(2027, 8, 2), created=at(date(2027, 3, 22)))
    with db.tx("admin", REASON) as conn:
        _complete_stages(conn, p6, "admin", {1}, date(2027, 3, 23), date(2027, 5, 7))
        st = {s["nr"]: s for s in _steps(p6)}
        _start(conn, p6, st["2.1"]["id"], "admin", at(date(2027, 5, 15), 10))

    # P7: blocked by hand
    p7 = _create("bolek", ids, wspolnota=2, budynek=4, piony=[1, 2, 3, 4, 5, 6], szablon="remont_balkonow_bez_inspektora",
                 start=None, created=at(date(2027, 4, 12)))
    with db.tx("bolek", REASON) as conn:
        first = _steps(p7)[0]
        _start(conn, p7, first["id"], "bolek", at(date(2027, 4, 20)))
        reason, since = "Czekamy na uchwałę o finansowaniu z funduszu remontowego", at(date(2027, 5, 3), 9)
        conn.execute("UPDATE app.projekt SET zablokowany = true, zablokowany_powod = %s, zablokowany_od = %s WHERE id = %s",
                     (reason, since, p7))
        events.log_event(conn, p7, "projekt_zablokowany", "bolek", dane={"powod": reason}, czas=since)

    # Due dates for open steps, some already past on the demo clock (Start: "Najbardziej zaległe").
    # Set without events, so P1 keeps its six idle days.
    dues = [(p7, "1.1", date(2027, 4, 30)), (p6, "2.1", date(2027, 5, 7)), (p2, "4.1", date(2027, 5, 12)),
            (p1, "1.2", date(2027, 5, 14)), (p3, "6.2", date(2027, 5, 14)), (p1, "1.5", date(2027, 5, 21)),
            (p1, "1.3", date(2027, 5, 28)), (p2, "4.2", date(2027, 6, 4))]
    with db.tx("seed", REASON) as conn:
        for pid, nr, due in dues:
            conn.execute("UPDATE app.krok_projektu SET termin = %s WHERE projekt_id = %s AND nr = %s", (due, pid, nr))

    return {"projekty": db.row("SELECT count(*) AS n FROM app.projekt")["n"],
            "kroki": db.row("SELECT count(*) AS n FROM app.krok_projektu")["n"],
            "zdarzenia": db.row("SELECT count(*) AS n FROM app.zdarzenie")["n"]}
