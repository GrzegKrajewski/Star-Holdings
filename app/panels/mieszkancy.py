"""Residents: the notice, the T-7 reminder and readiness per lokal (APP_SPEC 6.7, 8.1; to-be map 4.1–4.3).

komunikat: the step's akcja_ai picks the draft. `ogloszenie` gives the email, the stairwell text (also as
PDF) and the app text; `przypomnienie` goes only to lokale without an answer. The AI sees building,
piony, lokal numbers, dates and the administrator's contact, never owners' names. Wyślij sends one
message with the owners in BCC. Owners without email are listed with their phone.

gotowosc: readiness per lokal in scope, one form per row. No answer means not checked, not blocked.
The "Usuń przeszkody" step lists lokale in przeszkoda or odmowa first, with the owner's phone.
"""

from __future__ import annotations

import smtplib
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Annotated, Any, NamedTuple

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import Response

from app import db, docs_out, drafts, events, mail, projects
from app.ai import client as ai
from app.panels import register
from app.web import CurrentUser, flash, redirect

router = APIRouter()

NIE_SPRAWDZONO = "nie sprawdzono"
STATUSY = (NIE_SPRAWDZONO, "gotowy", "przeszkoda", "odmowa")
PRZESZKODY = ("przeszkoda", "odmowa")
KANALY = (("email", "e-mail"), ("telefon", "telefon"), ("whatsapp", "WhatsApp"),
          ("osobiscie", "osobiście"), ("inny", "inny"))
DOT = {"gotowy": "zakonczony", "przeszkoda": "zablokowany", "odmowa": "zablokowany"}
PODSUMOWANIE = (("gotowy", "gotowy"), (NIE_SPRAWDZONO, "bez odpowiedzi"), ("przeszkoda", "przeszkoda"),
                ("odmowa", "odmowa"))
AKCJE = ("ogloszenie", "przypomnienie")
CO_USUNAC = "zabudowy, szklenia, anteny, kwiaty, meble"
SPOSOB = "odpowiedź na tę wiadomość albo telefon do administratora"

LOKALE_SQL = """
    SELECT lokal_id, numer_lokalu, klatka, pion, pietro, wlasciciel, email, telefon,
           gotowosc, gotowosc_opis, gotowosc_kanal, gotowosc_data
    FROM app.v_lokal_projektu
    WHERE projekt_id = %s AND dotyczy
    ORDER BY numer_lokalu, lokal_id
"""


# --- reading -------------------------------------------------------------------------------

def lokale(pid: int) -> list[dict[str, Any]]:
    """Lokale in the project's scope (dotyczy), by number, with owner contact and readiness."""
    return db.rows(LOKALE_SQL, (pid,))


def akcja_of(krok: dict[str, Any]) -> str:
    return krok["akcja_ai"] if krok.get("akcja_ai") in AKCJE else "ogloszenie"


def target(rows: list[dict[str, Any]], akcja: str) -> list[dict[str, Any]]:
    """The lokale a message is for: all in scope, or (reminder) those without an answer."""
    return [r for r in rows if r["gotowosc"] == NIE_SPRAWDZONO] if akcja == "przypomnienie" else rows


def addresses(rows: list[dict[str, Any]]) -> list[str]:
    """Owners' emails, once each (an owner of two lokale gets one copy)."""
    seen: dict[str, str] = {}
    for r in rows:
        email = (r["email"] or "").strip()
        if email and email.lower() not in seen:
            seen[email.lower()] = email
    return list(seen.values())


def _wlascicieli(n: int) -> str:
    """For "Do: …" and "Wysłano do …" (genitive)."""
    return f"{n} właściciela" if n == 1 else f"{n} właścicieli"


def _adresatow(n: int) -> str:
    if n == 1:
        return "1 adresat"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} adresaci"
    return f"{n} adresatów"


def _d(value: date | datetime | None) -> str:
    return value.strftime("%d.%m.%Y") if value else ""


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip()) if value and value.strip() else None
    except ValueError:
        return None


def _items(text: str) -> list[str]:
    return [t.strip() for t in (text or "").replace(";", ",").split(",") if t.strip()]


def _administrator(p: dict[str, Any]) -> dict[str, Any] | None:
    return db.row("SELECT imie, nazwisko, telefon, email FROM crm.administrator WHERE id = %s",
                  (p["administrator_id"],))


def _signature(p: dict[str, Any], user: dict[str, Any]) -> str:
    """The stairwell notice's {podpis}: the administrator with phone, else the user."""
    a = _administrator(p)
    return f"{a['imie']} {a['nazwisko']}, tel. {a['telefon']}" if a else user["name"]


def _load(kid: int, typ: str) -> tuple[dict[str, Any], dict[str, Any]]:
    krok = db.row(f"SELECT {projects.STEP_COLS} FROM app.krok_projektu WHERE id = %s AND usunieto IS NULL", (kid,))
    if krok is None or krok["typ"] != typ:
        raise HTTPException(404, "Nie ma takiego kroku.")
    p = db.row(projects.PROJECT_SQL + " AND p.id = %s", (krok["projekt_id"],))
    if p is None:
        raise HTTPException(404, "Nie ma takiego projektu.")
    return krok, p


def _url(pid: int, kid: int) -> str:
    return f"/projekty/{pid}?krok={kid}"


def _piony(p: dict[str, Any], rows: list[dict[str, Any]]) -> list[int]:
    zakres = p.get("zakres") or {}
    if zakres.get("poziom") == "pion" and zakres.get("wartosci"):
        return sorted(int(v) for v in zakres["wartosci"])
    return sorted({r["pion"] for r in rows})


def ai_inputs(akcja: str, p: dict[str, Any], rows: list[dict[str, Any]], *, co_usunac: str,
              sposob: str = "") -> dict[str, Any]:
    """Inputs for ogloszenie / przypomnienie (prompts/<akcja>.md). Lokal numbers only, no owners."""
    b = db.row("SELECT ulica, numer, kod_pocztowy, miasto FROM crm.budynek WHERE id = %s", (p["budynek_id"],))
    adres = f"{b['ulica']} {b['numer']}, {b['kod_pocztowy']} {b['miasto']}" if b else p["budynek"]
    a = _administrator(p)
    start, koniec = p["start_plan"], p["koniec_plan"]
    dzien_przed = _d(start - timedelta(days=1)) if start else ""
    common: dict[str, Any] = {
        "projekt": {"kod": p["kod"], "nazwa": p["nazwa"], "wspolnota": p["wspolnota"], "adres_budynku": adres},
        "piony": _piony(p, rows),
        "co_usunac": _items(co_usunac),
        "kontakt": ({"administrator": f"{a['imie']} {a['nazwisko']}", "telefon": a["telefon"], "email": a["email"]}
                    if a else {}),
    }
    if akcja == "przypomnienie":
        last = db.row("SELECT max(przekazano) AS t FROM app.wiadomosc WHERE projekt_id = %s "
                      "AND szablon = 'ogloszenie' AND status = 'przekazana'", (p["id"],))
        return {**common,
                "lokale_bez_odpowiedzi": [r["numer_lokalu"] for r in target(rows, akcja)],
                "terminy": {"od": _d(start), "do": _d(koniec), "odpowiedz_do": dzien_przed},
                "poprzednie_ogloszenie": _d(last["t"] if last else None)}
    return {**common,
            "lokale": [r["numer_lokalu"] for r in rows],
            "liczba_lokali": len(rows),
            "terminy": {"od": _d(start), "do": _d(koniec), "oproznic_do": dzien_przed},
            "sposob_odpowiedzi": sposob.strip()}


# --- writing -------------------------------------------------------------------------------

class Readiness(NamedTuple):
    projekt_id: int
    numer_lokalu: int
    zmieniono: bool


def set_readiness(aktor: str, kid: int, lokal_id: int, *, gotowosc: str, kanal: str = "",
                  data: date | None = None, opis: str = "") -> Readiness:
    """Record one lokal's answer (F-22). 'nie sprawdzono' clears channel and date; a blank date is
    the demo today. Logs gotowosc_zmieniona with the lokal number and the old and new status."""
    if gotowosc not in STATUSY:
        raise projects.ActionError("Wybierz status gotowości.")
    if kanal and kanal not in dict(KANALY):
        raise projects.ActionError("Nieznany kanał odpowiedzi.")
    note = opis.strip() or None
    with db.tx(aktor, "Gotowość lokalu") as conn:
        s = projects._lock_step(conn, kid)
        if s["typ"] != "gotowosc":
            raise projects.ActionError("Ten krok nie zapisuje gotowości.")
        old = conn.execute(
            "SELECT pl.gotowosc, pl.gotowosc_kanal, pl.gotowosc_data, pl.gotowosc_opis, l.numer_lokalu "
            "FROM app.projekt_lokal pl JOIN crm.lokal l ON l.id = pl.lokal_id "
            "WHERE pl.projekt_id = %s AND pl.lokal_id = %s AND pl.dotyczy FOR UPDATE OF pl",
            (s["projekt_id"], lokal_id)).fetchone()
        if old is None:
            raise projects.ActionError("Ten lokal nie należy do zakresu projektu.")
        answered = gotowosc != NIE_SPRAWDZONO
        new = (gotowosc, (kanal or None) if answered else None,
               (data or events.demo_today(conn)) if answered else None, note)
        if new == (old["gotowosc"], old["gotowosc_kanal"], old["gotowosc_data"], old["gotowosc_opis"]):
            return Readiness(s["projekt_id"], old["numer_lokalu"], False)
        conn.execute(
            "UPDATE app.projekt_lokal SET gotowosc = %s, gotowosc_kanal = %s, gotowosc_data = %s, gotowosc_opis = %s "
            "WHERE projekt_id = %s AND lokal_id = %s", (*new, s["projekt_id"], lokal_id))
        events.log_event(conn, s["projekt_id"], "gotowosc_zmieniona", aktor, krok=kid,
                         dane={"lokal": old["numer_lokalu"], "lokal_id": lokal_id, "z": old["gotowosc"],
                               "na": gotowosc, "kanal": new[1], "data": new[2].isoformat() if new[2] else None})
        projects._touch(conn, s, aktor)
    return Readiness(s["projekt_id"], old["numer_lokalu"], True)


def set_dates(aktor: str, kid: int, start: date | None, koniec: date | None) -> bool:
    """Start and end of the works on the project ("Data startu musi być ustalona")."""
    if start is None:
        raise projects.ActionError("Podaj datę startu robót.")
    if koniec is not None and koniec < start:
        raise projects.ActionError("Koniec robót nie może być przed startem.")
    with db.tx(aktor, "Terminy robót") as conn:
        s = projects._lock_step(conn, kid)
        p = conn.execute("SELECT start_plan, koniec_plan FROM app.projekt WHERE id = %s FOR UPDATE",
                         (s["projekt_id"],)).fetchone()
        if (p["start_plan"], p["koniec_plan"]) == (start, koniec):
            return False
        conn.execute("UPDATE app.projekt SET start_plan = %s, koniec_plan = %s WHERE id = %s",
                     (start, koniec, s["projekt_id"]))
        events.log_event(conn, s["projekt_id"], "terminy_zmienione", aktor, krok=kid,
                         dane={"start_plan": start.isoformat(), "koniec_plan": koniec.isoformat() if koniec else None})
        projects._touch(conn, s, aktor)
    return True


# --- komunikat -------------------------------------------------------------------------------

@register("komunikat")
def komunikat_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    akcja = akcja_of(krok)
    rows = lokale(projekt["id"])
    cel = target(rows, akcja)
    n = len(addresses(cel))
    szkic = drafts.latest(krok["id"], akcja)
    extra = (szkic or {}).get("zalaczniki") or {}
    podpis = {"podpis": _signature(projekt, user)} if akcja == "ogloszenie" else {}
    wyslane = [{**w, "adresaci": _adresatow(len([a for a in (w["do_adres"] or "").split(",") if a.strip()]))}
               for w in drafts.sent(krok["id"], akcja)]
    return {
        "akcja": akcja,
        "lokale": rows,
        "cel": cel,
        "adresy": n,
        "bez_emaila": [r for r in cel if not r["email"]],
        "szkic": szkic,
        "adresaci": [f"{_wlascicieli(n)} w kopii ukrytej (BCC)"],
        "tekst_klatka": drafts.fill(extra.get("tekst_klatka") or "", podpis),
        "tekst_aplikacja": drafts.fill(extra.get("tekst_aplikacja") or "", podpis),
        "wyslane": wyslane,
        "co_usunac": CO_USUNAC,
        "sposob": SPOSOB,
    }


@router.post("/panel/komunikat/{kid}/terminy")
def komunikat_terminy(request: Request, user: CurrentUser, kid: int,
                      start_plan: Annotated[str, Form()] = "", koniec_plan: Annotated[str, Form()] = "") -> Response:
    _krok, p = _load(kid, "komunikat")
    try:
        if set_dates(user["login"], kid, _date(start_plan), _date(koniec_plan)):
            flash(request, "Zapisano terminy robót.")
    except projects.ActionError as e:
        flash(request, str(e))
    return redirect(_url(p["id"], kid))


@router.post("/panel/komunikat/{kid}/przygotuj")
def komunikat_przygotuj(request: Request, user: CurrentUser, kid: int,
                        co_usunac: Annotated[str, Form()] = CO_USUNAC,
                        sposob: Annotated[str, Form()] = SPOSOB) -> Response:
    krok, p = _load(kid, "komunikat")
    url, akcja = _url(p["id"], kid), akcja_of(krok)
    if p["start_plan"] is None:
        flash(request, "Data startu musi być ustalona: wpisz start robót i zapisz terminy.")
        return redirect(url)
    if drafts.latest(kid, akcja):
        flash(request, "Najpierw wyślij albo odrzuć obecny szkic.")
        return redirect(url)
    rows = lokale(p["id"])
    cel = target(rows, akcja)
    if not cel:
        flash(request, "Wszystkie lokale odpowiedziały." if akcja == "przypomnienie"
              else "Projekt nie ma lokali w zakresie.")
        return redirect(url)
    result = ai.run(akcja, ai_inputs(akcja, p, rows, co_usunac=co_usunac, sposob=sposob),
                    projekt_id=p["id"], krok_id=kid, aktor=user["login"])
    data = result.data or {}
    if akcja == "ogloszenie":
        drafts.create(user["login"], projekt_id=p["id"], krok_id=kid, akcja=akcja,
                      temat=data.get("temat_email") or "", tresc=data.get("tresc_email") or "", result=result,
                      dodatki={"tekst_klatka": data.get("tekst_klatka") or "",
                               "tekst_aplikacja": data.get("tekst_aplikacja") or ""})
    else:
        drafts.create(user["login"], projekt_id=p["id"], krok_id=kid, akcja=akcja,
                      temat=data.get("temat") or "", tresc=data.get("tresc") or "", result=result,
                      dodatki={"lokale": [r["numer_lokalu"] for r in cel]})
    return redirect(url)


@router.post("/panel/komunikat/{kid}/szkic")
def komunikat_szkic(request: Request, user: CurrentUser, kid: int,
                    wiadomosc_id: Annotated[int, Form()] = 0, decyzja: Annotated[str, Form()] = "",
                    temat: Annotated[str, Form()] = "", tresc: Annotated[str, Form()] = "") -> Response:
    _krok, p = _load(kid, "komunikat")
    url = _url(p["id"], kid)
    d = db.row("SELECT id, krok, szablon FROM app.wiadomosc WHERE id = %s", (wiadomosc_id,))
    if d is None or d["krok"] != str(kid) or d["szablon"] not in AKCJE:
        flash(request, "Nie ma takiego szkicu.")
        return redirect(url)
    try:
        if decyzja == "odrzuc":
            drafts.reject(user["login"], d["id"])
            flash(request, "Szkic odrzucony.")
        elif decyzja == "wyslij":
            if not tresc.strip():
                raise projects.ActionError("Treść wiadomości jest pusta.")
            to = addresses(target(lokale(p["id"]), d["szablon"]))
            drafts.send(user["login"], d["id"], temat=temat, tresc=tresc, recipients=[(a, {}) for a in to],
                        bcc_mode=True)
            flash(request, f"Wysłano do {_wlascicieli(len(to))} w kopii ukrytej (BCC).")
    except (mail.RecipientRefused, mail.MailNotConfigured, projects.ActionError) as e:
        flash(request, str(e))
    except (smtplib.SMTPException, OSError) as e:
        flash(request, f"Nie udało się wysłać wiadomości: {e}")
    return redirect(url)


@router.get("/panel/komunikat/{kid}/pdf/{wid}")
def komunikat_pdf(user: CurrentUser, kid: int, wid: int) -> Response:
    """The stairwell notice of one draft or sent notice, as PDF."""
    _krok, p = _load(kid, "komunikat")
    d = db.row("SELECT zalaczniki FROM app.wiadomosc WHERE id = %s AND krok = %s AND szablon = 'ogloszenie' "
               "AND status IN ('szkic', 'przekazana')", (wid, str(kid)))
    text = drafts.fill(((d or {}).get("zalaczniki") or {}).get("tekst_klatka") or "",
                       {"podpis": _signature(p, user)}).strip()
    if not text:
        raise HTTPException(404, "Nie ma takiego ogłoszenia.")
    lines = text.splitlines()
    tytul = "OGŁOSZENIE"
    if lines[0].strip().upper() == tytul:
        lines = lines[1:]
    with db.connection() as conn:
        today = events.demo_today(conn)
    body = docs_out.ogloszenie_pdf(tytul, "\n".join(lines).strip(), wspolnota=p["wspolnota"], data=today)
    return Response(body, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="ogloszenie-{p["kod"]}.pdf"'})


# --- gotowosc --------------------------------------------------------------------------------

@register("gotowosc")
def gotowosc_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    rows = [{**r, "dot": DOT.get(r["gotowosc"], "")} for r in lokale(projekt["id"])]
    counts = Counter(r["gotowosc"] for r in rows)
    przeszkody = "przeszkod" in (krok.get("nazwa") or "").lower()
    chase = [r for r in rows if r["gotowosc"] in PRZESZKODY] if przeszkody else []
    with db.connection() as conn:
        today = events.demo_today(conn)
    return {
        "lokale": rows,
        "podsumowanie": [{"etykieta": label, "n": counts.get(status, 0), "dot": DOT.get(status, "")}
                         for status, label in PODSUMOWANIE],
        "przeszkody": przeszkody,
        "do_kontaktu": chase,
        "pozostale": [r for r in rows if r not in chase],
        "statusy": STATUSY,
        "kanaly": KANALY,
        "dzis": today,
    }


@router.post("/panel/gotowosc/{kid}/lokal/{lokal_id}")
def gotowosc_zapisz(request: Request, user: CurrentUser, kid: int, lokal_id: int,
                    gotowosc: Annotated[str, Form()] = "", kanal: Annotated[str, Form()] = "",
                    data: Annotated[str, Form()] = "", opis: Annotated[str, Form()] = "") -> Response:
    """One row's Zapisz. From HTMX the panel refreshes in place (no flash); on an error the page reloads."""
    _krok, p = _load(kid, "gotowosc")
    htmx = bool(request.headers.get("HX-Request"))
    try:
        r = set_readiness(user["login"], kid, lokal_id, gotowosc=gotowosc, kanal=kanal, data=_date(data), opis=opis)
    except projects.ActionError as e:
        flash(request, str(e))
        if htmx:
            return Response(status_code=200, headers={"HX-Refresh": "true"})
        return redirect(_url(p["id"], kid))
    if r.zmieniono and not htmx:
        flash(request, f"Lokal {r.numer_lokalu}: {gotowosc}.")
    return redirect(_url(p["id"], kid))
