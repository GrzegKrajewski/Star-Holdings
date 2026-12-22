"""The tabs Start, Dane, Opcje and Instrukcja (APP_SPEC 5.1, 5.4, 5.5, 5.6).

Every write runs in one db.tx() with the acting user's login and pairs with an app.zdarzenie row;
events outside a project carry projekt_id NULL (dane_podglad, ustawienia_zmienione, ...).
"""

from __future__ import annotations

import imaplib
import importlib
import re
from datetime import date
from decimal import Decimal
from email.utils import parseaddr
from typing import Annotated, Any
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from markupsafe import Markup, escape

from app import auth, config, db, drafts, events, mail, money, presets, projects, rules
from app.ai import client as ai_client
from app.web import CurrentUser, flash, page, partial, redirect

router = APIRouter()

INSTRUKCJA = config.ROOT / "docs" / "instrukcja.md"
MIN_QUERY = 2
MAX_ROWS = 100
AI_MODE_LABEL = {"live": "Na żywo", "cache_first": "Najpierw pamięć", "cache_only": "Tylko pamięć"}
BACK_TO = ("/", "/opcje")  # where "Sprawdź skrzynkę" may return
COUNT_LABEL = {"wspolnoty": "wspólnoty", "wlasciciele": "właściciele", "uzytkownicy": "użytkownicy",
               "pamiec_ai": "pamięć AI", "kontrahenci": "kontrahenci"}


# --- Start (APP_SPEC 5.1) -----------------------------------------------------------------------

TOP_OVERDUE = 5
SHOW_ACTIONABLE, SHOW_ALL_OPEN = "dzialanie", "otwarte"
EVERYONE = "wszyscy"


def open_steps() -> list[dict[str, Any]]:
    """Every open step of every live project, numbered as in the project view (stage.position)."""
    with db.connection() as conn:
        today = events.demo_today(conn)
        steps = conn.execute(
            f"SELECT {projects.STEP_COLS} FROM app.krok_projektu WHERE usunieto IS NULL AND projekt_id IN ("
            "  SELECT id FROM app.projekt WHERE usunieto IS NULL) "
            "ORDER BY projekt_id, etap_nr, kolejnosc, id").fetchall()
        names = {r["id"]: r["nazwa"] for r in conn.execute(
            "SELECT id, nazwa FROM app.projekt WHERE usunieto IS NULL").fetchall()}
    owners = {u["id"]: u["imie_nazwisko"] for u in projects.users()}
    by_project: dict[int, list[dict[str, Any]]] = {}
    for s in steps:
        by_project.setdefault(s["projekt_id"], []).append(s)
    out: list[dict[str, Any]] = []
    for pid, st in by_project.items():
        rs = [projects.to_rule(s) for s in st]
        position: dict[int, int] = {}
        for s, r in zip(st, rs):
            position[s["etap_nr"]] = position.get(s["etap_nr"], 0) + 1
            if rules.is_done(r):
                continue
            late = (today - s["termin"]).days if rules.overdue(r, today) else 0
            out.append({"id": s["id"], "projekt_id": pid, "projekt": names.get(pid, ""),
                        "numer": f"{s['etap_nr']}.{position[s['etap_nr']]}", "nazwa": s["nazwa"],
                        "termin": s["termin"], "status": s["status"], "etap_nr": s["etap_nr"],
                        "kolejnosc": s["kolejnosc"], "wlasciciel_id": s["wlasciciel_id"],
                        "wlasciciel": owners.get(s["wlasciciel_id"], ""),
                        "dzialanie": rules.actionable(r, rs), "po_terminie": late > 0, "dni_po_terminie": late,
                        "po_terminie_txt": f"{late} {rules.days_word(late)} po terminie" if late else ""})
    return out


def tasks(owner_id: int | None, all_open: bool = False,
          steps: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Open steps of one person (None: everyone), only the actionable ones unless all_open.

    Sorted by due date, steps without a date last.
    """
    found = [s for s in (open_steps() if steps is None else steps)
             if (owner_id is None or s["wlasciciel_id"] == owner_id) and (all_open or s["dzialanie"])]
    found.sort(key=lambda t: (t["termin"] is None, t["termin"] or date.max, t["projekt"], t["etap_nr"],
                              t["kolejnosc"]))
    return found


def overdue_steps(steps: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Open steps past their due date across all live projects, the most days overdue first."""
    late = [s for s in (open_steps() if steps is None else steps) if s["po_terminie"]]
    late.sort(key=lambda s: (-s["dni_po_terminie"], s["projekt"], s["etap_nr"], s["kolejnosc"]))
    return late


def to_approve(login: str) -> list[dict[str, Any]]:
    """What waits for my click: my unsent AI drafts, others' rozdzielniki, new emails."""
    items: list[dict[str, Any]] = []
    names = projects.names_by_login()
    for w in db.rows(
            "SELECT w.projekt_id, w.krok, w.temat, w.szablon, w.utworzono, p.nazwa AS projekt "
            "FROM app.wiadomosc w JOIN app.projekt p ON p.id = w.projekt_id "
            "WHERE w.status = 'szkic' AND lower(w.utworzyl) = lower(%s) AND p.usunieto IS NULL "
            "ORDER BY w.utworzono DESC, w.id DESC", (login,)):
        krok = (w["krok"] or "").strip()
        items.append({"rodzaj": "Szkic AI", "opis": w["temat"] or w["szablon"], "projekt": w["projekt"],
                      "link": f"/projekty/{w['projekt_id']}" + (f"?krok={krok}" if krok.isdigit() else ""),
                      "kiedy": w["utworzono"]})
    for r in db.rows(
            "SELECT r.projekt_id, r.numer, r.obliczyl, r.obliczono, p.nazwa AS projekt, "
            "  (SELECT k.id FROM app.krok_projektu k WHERE k.projekt_id = r.projekt_id AND k.bloki ? 'rozliczenie' "
            "   AND k.usunieto IS NULL ORDER BY k.etap_nr, k.kolejnosc, k.id LIMIT 1) AS krok_id "
            "FROM app.rozdzielnik r JOIN app.projekt p ON p.id = r.projekt_id "
            "WHERE r.status = 'szkic' AND lower(r.obliczyl) <> lower(%s) AND p.usunieto IS NULL "
            "ORDER BY r.obliczono DESC, r.id DESC", (login,)):
        items.append({"rodzaj": "Rozdzielnik",
                      "opis": f"{r['numer']} · policzył(a) {names.get(r['obliczyl'], r['obliczyl'])}",
                      "projekt": r["projekt"],
                      "link": f"/projekty/{r['projekt_id']}" + (f"?krok={r['krok_id']}" if r["krok_id"] else ""),
                      "kiedy": r["obliczono"]})
    for e in db.rows(
            "SELECT e.od, e.temat, e.otrzymano, e.projekt_id, e.krok_id, p.nazwa AS projekt "
            "FROM app.email_przychodzacy e LEFT JOIN app.projekt p ON p.id = e.projekt_id "
            "WHERE e.status = 'nowy' ORDER BY e.otrzymano DESC, e.id DESC"):
        sender = parseaddr(e["od"])[0] or e["od"]
        link = None
        if e["projekt_id"]:
            link = f"/projekty/{e['projekt_id']}" + (f"?krok={e['krok_id']}" if e["krok_id"] else "")
        items.append({"rodzaj": "E-mail", "opis": f"{sender}: {e['temat'] or ''}", "projekt": e["projekt"] or "",
                      "link": link, "kiedy": e["otrzymano"]})
    return items


def recent_changes(uid: int) -> list[dict[str, Any]]:
    """The last 8 events across projects I own or in which I own a step."""
    users = projects.users()
    names = {u["login"]: u["imie_nazwisko"] for u in users}
    user_names = {u["id"]: u["imie_nazwisko"] for u in users}
    found = db.rows(
        "SELECT z.id, z.typ, z.aktor, z.dane, z.czas, z.krok, z.projekt_id, p.nazwa AS projekt "
        "FROM app.zdarzenie z JOIN app.projekt p ON p.id = z.projekt_id "
        "WHERE p.usunieto IS NULL AND (p.wlasciciel_id = %(uid)s OR EXISTS ("
        "  SELECT 1 FROM app.krok_projektu k WHERE k.projekt_id = p.id AND k.wlasciciel_id = %(uid)s "
        "  AND k.usunieto IS NULL)) "
        "ORDER BY z.czas DESC, z.id DESC LIMIT 5", {"uid": uid})
    return [{**e, "kto": names.get(e["aktor"], e["aktor"]), "opis": projects.describe(e, names, user_names),
             "link": f"/projekty/{e['projekt_id']}" + (f"?krok={e['krok']}" if (e["krok"] or "").isdigit() else "")}
            for e in found]


@router.get("/", response_class=HTMLResponse)
def start(request: Request, user: CurrentUser, osoba: str = "", pokaz: str = SHOW_ACTIONABLE) -> HTMLResponse:
    """Osoba: a user id or "wszyscy" (default: me). Pokaż: actionable steps (default) or all open ones."""
    users = projects.users()
    owner: int | None = user["id"]
    if osoba == EVERYONE:
        owner = None
    elif osoba.isdigit() and int(osoba) in {u["id"] for u in users}:
        owner = int(osoba)
    all_open = pokaz == SHOW_ALL_OPEN
    steps = open_steps()
    late = overdue_steps(steps)
    board = projects.board()
    approve = to_approve(user["login"])
    kpi = [(len(board[rules.COL_W_TOKU]), "Projekty w toku"), (len(board[rules.COL_ZABLOKOWANE]), "Zablokowane"),
           (len(late), "Kroki po terminie"), (len(approve), "Do zatwierdzenia")]
    return page(request, "start.html", user, "start", kpi=kpi, uzytkownicy=users, osoba=owner,
                pokaz=SHOW_ALL_OPEN if all_open else SHOW_ACTIONABLE, moje=owner == user["id"],
                zadania=tasks(owner, all_open, steps), do_zatwierdzenia=approve,
                zmiany=recent_changes(user["id"]), zalegle=late[:TOP_OVERDUE],
                zablokowane=board[rules.COL_ZABLOKOWANE])


def check_inbox(login: str) -> str:
    """Fetch unread mail and store it in one transaction; returns the message to flash."""
    try:
        found = mail.fetch_unread()
    except mail.MailNotConfigured as e:
        return str(e)
    except (imaplib.IMAP4.error, OSError) as e:
        return f"Nie udało się sprawdzić skrzynki: {e}"
    own = (mail.status().get("address") or "").strip().lower()   # our own sent mail is not incoming
    found = [m for m in found if not (own and m.sender_address == own)]
    kanal = mail.CHANNEL_DEMO if mail.mode() == mail.MODE_DEMO else mail.CHANNEL_IMAP
    with db.tx(login, "Sprawdź skrzynkę") as conn:
        stored = [i for i in (mail.store_incoming(conn, m, login) for m in found) if i is not None]
        events.log_event(conn, None, "skrzynka_sprawdzona", login,  # type: ignore[arg-type]
                         dane={"pobrane": len(found), "nowe": len(stored), "email_ids": stored, "kanal": kanal})
    if not found:
        return "Brak nowych wiadomości."
    return f"Nowe wiadomości: {len(stored)}."


@router.post("/start/sprawdz-skrzynke")
def inbox(request: Request, user: CurrentUser, wroc: Annotated[str, Form()] = "/") -> Response:
    flash(request, check_inbox(user["login"]))
    return redirect(wroc if wroc in BACK_TO else "/")


# --- Dane (APP_SPEC 5.4) ------------------------------------------------------------------------

OWNER_SQL = """
    SELECT lokal_id, wlasciciel_id, imie, nazwisko, imie || ' ' || nazwisko AS imie_nazwisko, wspolnota,
           adres_lokalu, telefon, email, rachunek_bankowy, udzial, powierzchnia_balkonow_m2
    FROM crm.v_lokal
"""
COMPANY_SQL = "SELECT id, nazwa, nip, typ, osoba_kontaktowa, telefon, email FROM crm.kontrahent"


def _like(q: str) -> str:
    """An ILIKE pattern that treats the user's text literally."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _search_params(q: str) -> dict[str, Any]:
    """A query that looks like a phone number or NIP also matches on digits alone ("501100201")."""
    digits = re.sub(r"\D", "", q)
    phone_like = re.fullmatch(r"[\d\s+()./-]+", q) is not None and len(digits) >= 3
    return {"p": _like(q), "q": q, "d": digits if phone_like else "", "dp": f"%{digits}%", "limit": MAX_ROWS}


def _pl(value: Decimal | None, places: int) -> str:
    return "" if value is None else f"{value:.{places}f}".replace(".", ",")


def _owner_view(r: dict[str, Any]) -> dict[str, Any]:
    return {**r, "udzial_txt": _pl(r["udzial"], 6), "balkon_txt": _pl(r["powierzchnia_balkonow_m2"], 2)}


def search_owners(q: str) -> list[dict[str, Any]]:
    found = db.rows(OWNER_SQL + r"""
        WHERE imie ILIKE %(p)s OR nazwisko ILIKE %(p)s OR imie || ' ' || nazwisko ILIKE %(p)s
           OR nazwisko || ' ' || imie ILIKE %(p)s OR adres_lokalu ILIKE %(p)s OR email ILIKE %(p)s
           OR telefon ILIKE %(p)s OR numer_lokalu::text = %(q)s
           OR (%(d)s <> '' AND regexp_replace(telefon, '\D', '', 'g') LIKE %(dp)s)
        ORDER BY nazwisko, imie, adres_lokalu LIMIT %(limit)s""", _search_params(q))
    return [_owner_view(r) for r in found]


def search_companies(q: str) -> list[dict[str, Any]]:
    return db.rows(COMPANY_SQL + r"""
        WHERE nazwa ILIKE %(p)s OR osoba_kontaktowa ILIKE %(p)s OR nip ILIKE %(p)s OR email ILIKE %(p)s
           OR telefon ILIKE %(p)s OR ulica || ' ' || numer ILIKE %(p)s
           OR (%(d)s <> '' AND (regexp_replace(telefon, '\D', '', 'g') LIKE %(dp)s
                                OR regexp_replace(nip, '\D', '', 'g') LIKE %(dp)s))
        ORDER BY nazwa LIMIT %(limit)s""", _search_params(q))


OVERVIEW_SQL = """
    SELECT (SELECT count(*) FROM crm.lokal)                                    AS lokale,
           (SELECT count(*) FROM crm.wspolnota)                                AS wspolnoty,
           (SELECT count(*) FROM crm.budynek)                                  AS budynki,
           (SELECT coalesce(sum(powierzchnia_m2), 0) FROM crm.lokal)           AS powierzchnia_lokali,
           (SELECT coalesce(sum(powierzchnia_balkonow_m2), 0) FROM crm.lokal)  AS powierzchnia_balkonow,
           (SELECT count(*) FROM crm.wlasciciel WHERE email IS NULL)           AS bez_emaila
"""


def overview() -> dict[str, str]:
    """The register's key numbers for the Dane tiles, in Polish format without decimals ("21 939").

    Empty when the database is down: the tiles are left out and the search box still renders.
    """
    try:
        found = db.row(OVERVIEW_SQL) or {}
    except db.DatabaseUnavailable:
        return {}
    return {k: money.format_amount(Decimal(v), 0) for k, v in found.items()}


COMMUNITIES_SQL = """
    SELECT w.nazwa,
           (SELECT count(*) FROM crm.budynek b WHERE b.wspolnota_id = w.id)  AS budynki,
           count(l.id)                                                       AS lokale,
           coalesce(sum(l.powierzchnia_m2), 0)                               AS powierzchnia
    FROM crm.wspolnota w
    LEFT JOIN crm.budynek b ON b.wspolnota_id = w.id
    LEFT JOIN crm.klatka k  ON k.budynek_id = b.id
    LEFT JOIN crm.lokal l   ON l.klatka_id = k.id
    GROUP BY w.id, w.nazwa
    ORDER BY w.nazwa
"""


def communities() -> list[dict[str, str]]:
    """One tile per wspólnota for Dane: name, flat area, buildings and lokale. Empty when the database is down."""
    try:
        found = db.rows(COMMUNITIES_SQL)
    except db.DatabaseUnavailable:
        return []
    return [{"nazwa": r["nazwa"], **{k: money.format_amount(Decimal(r[k]), 0)
                                     for k in ("budynki", "lokale", "powierzchnia")}} for r in found]


def search_results(q: str) -> dict[str, Any]:
    """The context of the results partial; a query needs at least MIN_QUERY characters."""
    q = q.strip()
    ctx: dict[str, Any] = {"q": q, "szukano": False, "wlasciciele": [], "firmy": [], "blad": None,
                           "limit": MAX_ROWS}
    if q and len(q) < MIN_QUERY:
        ctx["blad"] = f"Wpisz co najmniej {MIN_QUERY} znaki."
    elif q:
        ctx.update(szukano=True, wlasciciele=search_owners(q), firmy=search_companies(q))
    return ctx


@router.get("/dane", response_class=HTMLResponse)
def dane(request: Request, user: CurrentUser, q: str = "") -> HTMLResponse:
    return page(request, "dane.html", user, "dane", przeglad=overview(), wspolnoty=communities(),
                **search_results(q))


@router.get("/dane/wyniki", response_class=HTMLResponse)
def dane_results(request: Request, user: CurrentUser, q: str = "") -> HTMLResponse:
    """The live search: only the results, swapped into #wyniki as the user types."""
    return partial(request, "_dane_wyniki.html", **search_results(q))


def _card_text(pola: list[tuple[str, str]]) -> str:
    return "\n".join(f"{label}: {value}" for label, value in pola if value)


def _owner_card(lokal_id: int) -> dict[str, Any]:
    r = db.row(OWNER_SQL + " WHERE lokal_id = %s", (lokal_id,))
    if r is None:
        raise HTTPException(404, "Nie ma takiego lokalu.")
    r = _owner_view(r)
    pola = [("Imię i nazwisko", r["imie_nazwisko"]), ("Wspólnota", r["wspolnota"]),
            ("Adres lokalu", r["adres_lokalu"]), ("Telefon", r["telefon"]), ("E-mail", r["email"] or ""),
            ("Rachunek", r["rachunek_bankowy"] or ""), ("Udział", r["udzial_txt"]),
            ("m² balkonu", r["balkon_txt"])]
    return {"tytul": r["imie_nazwisko"], "pola": pola, "telefon": r["telefon"], "email": r["email"],
            "url": f"/dane/wlasciciel/{lokal_id}",
            "podglad": {"wlasciciel_id": r["wlasciciel_id"], "lokal_id": lokal_id}}


def _company_card(kid: int) -> dict[str, Any]:
    r = db.row(COMPANY_SQL + " WHERE id = %s", (kid,))
    if r is None:
        raise HTTPException(404, "Nie ma takiej firmy.")
    pola = [("Firma", r["nazwa"]), ("NIP", r["nip"]), ("Typ", (r["typ"] or "").capitalize()),
            ("Osoba kontaktowa", r["osoba_kontaktowa"]), ("Telefon", r["telefon"]), ("E-mail", r["email"] or "")]
    return {"tytul": r["nazwa"], "pola": pola, "telefon": r["telefon"], "email": r["email"],
            "url": f"/dane/firma/{kid}", "podglad": {"kontrahent_id": kid}}


def _show_card(request: Request, user: auth.User, card: dict[str, Any], q: str) -> HTMLResponse:
    """Opening a card writes nothing but one dane_podglad event: who looked at whose data."""
    with db.tx(user["login"], "Podgląd danych") as conn:
        events.log_event(conn, None, "dane_podglad", user["login"], dane=card["podglad"])  # type: ignore[arg-type]
    tel = re.sub(r"[^\d+]", "", card["telefon"] or "")
    return page(request, "dane.html", user, "dane", q=q.strip(), karta=card, tel=tel,
                kopiuj=_card_text(card["pola"]))


@router.get("/dane/wlasciciel/{lokal_id}", response_class=HTMLResponse)
def owner_card(request: Request, user: CurrentUser, lokal_id: int, q: str = "") -> HTMLResponse:
    return _show_card(request, user, _owner_card(lokal_id), q)


@router.get("/dane/firma/{kid}", response_class=HTMLResponse)
def company_card(request: Request, user: CurrentUser, kid: int, q: str = "") -> HTMLResponse:
    return _show_card(request, user, _company_card(kid), q)


def send_mail(login: str, address: str | None, temat: str, tresc: str, dane: dict[str, Any],
              nazwa: str = "") -> str:
    """Send one email after the allowlist check; returns the message to flash. `nazwa` ("Name (role)")
    goes into the To header and the message."""
    temat, tresc = temat.strip(), tresc.strip()
    if not address:
        return "Brak adresu e-mail."
    if not temat or not tresc:
        return "Uzupełnij temat i treść."
    try:
        if not mail.allowed(address):
            raise mail.RecipientRefused(address)
        header = drafts.header_address(address, {drafts.NAME: nazwa}) if nazwa else address
        sent = mail.send(header, temat, tresc)
    except (mail.RecipientRefused, mail.MailNotConfigured) as e:
        return str(e)
    except (OSError, ValueError) as e:
        return f"Nie udało się wysłać wiadomości: {e}"
    with db.tx(login, "E-mail z Dane") as conn:
        events.log_event(conn, None, "email_wyslany", login,  # type: ignore[arg-type]
                         dane={**dane, "do": address, "temat": temat, "kanal": sent.channel})
    via = {mail.CHANNEL_IMAP: " (przez IMAP: SMTP zablokowany na serwerze)",
           mail.CHANNEL_DEMO: " (skrzynka demo, bez sieci)"}.get(sent.channel, "")
    return f"Wiadomość wysłana do {nazwa or address}{via}."


def _card_url(url: str, q: str) -> str:
    return url + (f"?q={quote(q.strip())}" if q.strip() else "")


@router.post("/dane/wlasciciel/{lokal_id}/email")
def owner_email(request: Request, user: CurrentUser, lokal_id: int, temat: Annotated[str, Form()] = "",
                tresc: Annotated[str, Form()] = "", q: Annotated[str, Form()] = "") -> Response:
    card = _owner_card(lokal_id)
    flash(request, send_mail(user["login"], card["email"], temat, tresc, card["podglad"],
                             f"{card['tytul']} (właściciel lokalu)"))
    return redirect(_card_url(card["url"], q))


@router.post("/dane/firma/{kid}/email")
def company_email(request: Request, user: CurrentUser, kid: int, temat: Annotated[str, Form()] = "",
                  tresc: Annotated[str, Form()] = "", q: Annotated[str, Form()] = "") -> Response:
    card = _company_card(kid)
    flash(request, send_mail(user["login"], card["email"], temat, tresc, card["podglad"], card["tytul"]))
    return redirect(_card_url(card["url"], q))


# --- Opcje (APP_SPEC 5.6) -----------------------------------------------------------------------

def mcp_status() -> dict[str, Any] | None:
    """The MCP server's status ({"wlaczony", "adres", "narzedzia"}), or None when app.mcp_server is missing."""
    try:
        mcp_server = importlib.import_module("app.mcp_server")
    except ImportError:
        return None
    return mcp_server.status()


def save_settings(login: str, values: dict[str, str]) -> dict[str, Any]:
    """Upsert app.ustawienia; one ustawienia_zmienione event lists what changed. Returns the changes."""
    with db.tx(login, "Ustawienia") as conn:
        old = {k: events.setting(conn, k, "") for k in values}
        changes = {k: {"z": old[k] or None, "na": v} for k, v in values.items() if old[k] != v}
        for k in changes:
            conn.execute("INSERT INTO app.ustawienia (klucz, wartosc) VALUES (%s, %s) "
                         "ON CONFLICT (klucz) DO UPDATE SET wartosc = EXCLUDED.wartosc", (k, values[k]))
        if changes:
            events.log_event(conn, None, "ustawienia_zmienione", login,  # type: ignore[arg-type]
                             dane={"zmiany": changes})
    return changes


@router.get("/opcje", response_class=HTMLResponse)
def opcje(request: Request, user: CurrentUser) -> HTMLResponse:
    with db.connection() as conn:
        zegar = events.demo_today(conn)
        dni = events.setting(conn, "inactivity_days", "5")
    status = mail.status()
    missing = [name for name, ok in (("GMAIL_ADDRESS", status["address_set"]),
                                     ("GMAIL_APP_PASSWORD", status["password_set"]),
                                     ("ALLOWED_EMAIL_PATTERN", status["pattern_valid"])) if not ok]
    lista = [{"id": p.id, "nazwa": p.nazwa, "kroki": len(p.kroki)} for p in presets.presets().values()]
    tryb_poczty = mail.mode()
    if tryb_poczty == mail.MODE_DEMO:
        status = {**status, "kanal_opis": mail.CHANNEL_LABEL[mail.CHANNEL_DEMO]}
    return page(request, "opcje.html", user, "opcje", zegar=zegar, dni=dni, tryb=ai_client.current_mode(),
                tryby=AI_MODE_LABEL, poczta=status, brakuje=missing, adres_demo=config.demo_inbox(),
                tryb_poczty=tryb_poczty, tryby_poczty=mail.MODES,
                presety=lista, uzytkownicy=projects.users(), mcp=mcp_status())


@router.post("/opcje/zegar")
def opcje_clock(request: Request, user: CurrentUser, zegar_demo: Annotated[str, Form()] = "",
                inactivity_days: Annotated[str, Form()] = "") -> Response:
    try:
        day = date.fromisoformat(zegar_demo.strip())
    except ValueError:
        flash(request, "Podaj poprawną datę demo.")
        return redirect("/opcje")
    try:
        n = int(inactivity_days.strip())
    except ValueError:
        n = 0
    if not 1 <= n <= 365:
        flash(request, "Dni bez ruchu do blokady: liczba od 1 do 365.")
        return redirect("/opcje")
    changed = save_settings(user["login"], {"zegar_demo": day.isoformat(), "inactivity_days": str(n)})
    flash(request, "Zapisano ustawienia." if changed else "Bez zmian.")
    return redirect("/opcje")


@router.post("/opcje/tryb-ai")
def opcje_ai_mode(request: Request, user: CurrentUser, tryb_ai: Annotated[str, Form()] = "") -> Response:
    if tryb_ai not in ai_client.MODES:
        flash(request, "Nieznany tryb AI.")
        return redirect("/opcje")
    changed = save_settings(user["login"], {"tryb_ai": tryb_ai})
    flash(request, f"Tryb AI: {AI_MODE_LABEL[tryb_ai]}." if changed else "Bez zmian.")
    return redirect("/opcje")


@router.post("/opcje/tryb-poczty")
def opcje_mail_mode(request: Request, user: CurrentUser, tryb_poczty: Annotated[str, Form()] = "") -> Response:
    if tryb_poczty not in mail.MODES:
        flash(request, "Nieznany tryb poczty.")
        return redirect("/opcje")
    changed = save_settings(user["login"], {mail.MODE_SETTING: tryb_poczty})
    flash(request, f"Poczta: {mail.MODES[tryb_poczty]}." if changed else "Bez zmian.")
    return redirect("/opcje")


@router.post("/opcje/test-email")
def opcje_test_email(request: Request, user: CurrentUser) -> Response:
    address = config.demo_inbox()
    flash(request, send_mail(user["login"], address, "Star Holdings: testowy e-mail",
                             f"Wiadomość testowa z aplikacji Star Holdings, wysłana przez: {user['name']}.\n\n"
                             "Dane syntetyczne.", {"test": True}))
    return redirect("/opcje")


def _counts_text(counts: dict[str, int]) -> str:
    return ", ".join(f"{COUNT_LABEL.get(k, k.replace('_', ' '))} {v}" for k, v in counts.items())


@router.post("/opcje/reset")
def opcje_reset(request: Request, user: CurrentUser) -> Response:
    from db import seed as demo_seed  # imported on use: the seed pulls in the demo data builders

    try:
        counts = demo_seed.reset_demo()
    except (demo_seed.SeedError, db.DatabaseUnavailable, psycopg.Error) as e:
        flash(request, f"Reset nie powiódł się: {e}")
        return redirect("/opcje")
    # The users are recreated with the same logins; their ids may differ, so read them again.
    found = db.row("SELECT id, login, imie_nazwisko FROM app.uzytkownik WHERE lower(login) = lower(%s)",
                   (user["login"],))
    if found is None:
        auth.log_out(request)
        return redirect("/login")
    auth.log_in(request, auth.User(id=found["id"], login=found["login"], name=found["imie_nazwisko"]))
    with db.tx(found["login"], "Resetuj demo") as conn:
        events.log_event(conn, None, "demo_zresetowane", found["login"],  # type: ignore[arg-type]
                         dane={"liczby": counts})
    flash(request, "Demo zresetowane: " + _counts_text(counts) + ".")
    return redirect("/opcje")


# --- Instrukcja (APP_SPEC 5.5) ------------------------------------------------------------------

_INLINE = re.compile(r"`([^`]+)`|\*\*(.+?)\*\*")
_HEADING = re.compile(r"(#{1,3})\s+(.*)")
_BULLET = re.compile(r"[-*]\s+(.*)")
_NUMBERED = re.compile(r"(\d+)[.)]\s+(.*)")


def _inline(text: str) -> str:
    """**bold** and `code`; everything else HTML-escaped."""
    out, pos = [], 0
    for m in _INLINE.finditer(text):
        out.append(str(escape(text[pos:m.start()])))
        if m.group(1) is not None:
            out.append(f"<code>{escape(m.group(1))}</code>")
        else:
            out.append(f"<strong>{_inline(m.group(2))}</strong>")
        pos = m.end()
    out.append(str(escape(text[pos:])))
    return "".join(out)


def render_markdown(text: str) -> Markup:
    """A tiny Markdown subset: #, ## and ### headings, paragraphs, - and 1. lists, **bold**, `code`."""
    html: list[str] = []
    para: list[str] = []
    items: list[str] = []
    kind: str | None = None  # "ul" or "ol"
    start = 1

    def flush_para() -> None:
        if para:
            html.append(f"<p>{_inline(' '.join(para))}</p>")
            para.clear()

    def flush_list() -> None:
        nonlocal kind
        if kind:
            attr = f' start="{start}"' if kind == "ol" and start != 1 else ""
            html.append(f"<{kind}{attr}>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + f"</{kind}>")
            items.clear()
            kind = None

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush_para()
            flush_list()
            continue
        heading = _HEADING.fullmatch(line)
        bullet = None if heading else _BULLET.fullmatch(line)
        numbered = None if heading or bullet else _NUMBERED.fullmatch(line)
        if heading:
            flush_para()
            flush_list()
            level = len(heading.group(1))
            html.append(f"<h{level}>{_inline(heading.group(2).strip())}</h{level}>")
        elif bullet or numbered:
            flush_para()
            new_kind = "ul" if bullet else "ol"
            if kind != new_kind:
                flush_list()
                kind = new_kind
                start = int(numbered.group(1)) if numbered else 1
            items.append(bullet.group(1) if bullet else numbered.group(2))  # type: ignore[union-attr]
        elif kind and raw[:1] in (" ", "\t"):  # an indented line continues the list item
            items[-1] += " " + line
        else:
            flush_list()
            para.append(line)
    flush_para()
    flush_list()
    return Markup("\n".join(html))


@router.get("/instrukcja", response_class=HTMLResponse)
def instrukcja(request: Request, user: CurrentUser) -> HTMLResponse:
    text = INSTRUKCJA.read_text(encoding="utf-8") if INSTRUKCJA.is_file() else "Brak pliku `docs/instrukcja.md`."
    return page(request, "instrukcja.html", user, "instrukcja", tresc=render_markdown(text))
