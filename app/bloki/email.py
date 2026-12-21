"""Block `email`: write to a role, optionally drafted by AI, with a generated attachment, and collect replies.

Config (docs/BLOCKS.md): `do` (zarzad, wykonawcy, wykonawca, inspektor, mieszkancy), `szkic_ai` (one of the
eight AI actions, else a plain template), `zalacznik` (zalacznik_nr_1, ogloszenie_pdf), `odpowiedzi`
(oferty: the inbox and the code-computed comparison; podpis: signed copies, done when every party's copy
is in) and `podpis_osobiscie` (sign in person instead: upload the scan with date and place).

Every draft waits in the "Szkic AI" box: nothing leaves without Wyślij. The AI sees building, piony, lokal
numbers, company names and amounts, never owners' names or addresses. Every recipient passes the
allowlist in drafts.send. Owners get one message in BCC.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from email.utils import parseaddr
from typing import Annotated, Any

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from app import db, docs_out, drafts, events, money, projects
from app.ai import client as ai
from app.bloki import koszt, oferty, project, register, run, step
from app.web import CurrentUser

router = APIRouter()

PLAIN = "email"            # app.wiadomosc.szablon of a plain (non-AI) draft
NIE_SPRAWDZONO = "nie sprawdzono"
CO_USUNAC = "zabudowy, szklenia, anteny, kwiaty, meble"
SPOSOB = "odpowiedź na tę wiadomość albo telefon do administratora"
TERMIN_OFERT_DNI = 7

LOKALE_SQL = """
    SELECT lokal_id, numer_lokalu, klatka, pion, pietro, wlasciciel, email, telefon,
           gotowosc, gotowosc_opis, gotowosc_kanal, gotowosc_data, glos
    FROM app.v_lokal_projektu
    WHERE projekt_id = %s AND dotyczy
    ORDER BY numer_lokalu, lokal_id
"""


# --- owners (mieszkancy) -------------------------------------------------------------------

def lokale(pid: int) -> list[dict[str, Any]]:
    """Lokale in the project's scope, by number, with owner contact, readiness and vote."""
    return db.rows(LOKALE_SQL, (pid,))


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


def _d(value: date | None) -> str:
    return value.strftime("%d.%m.%Y") if value else ""


def _items(text: str) -> list[str]:
    return [t.strip() for t in (text or "").replace(";", ",").split(",") if t.strip()]


def _administrator(p: Mapping[str, Any]) -> dict[str, Any] | None:
    return db.row("SELECT imie, nazwisko, telefon, email FROM crm.administrator WHERE id = %s", (p["administrator_id"],))


def stairwell_signature(p: Mapping[str, Any], user_name: str) -> str:
    """The stairwell notice's {podpis}: the administrator with phone, else the user."""
    a = _administrator(p)
    return f"{a['imie']} {a['nazwisko']}, tel. {a['telefon']}" if a else user_name


def residents_inputs(akcja: str, p: Mapping[str, Any], rows: list[dict[str, Any]], *, co_usunac: str,
                     sposob: str = "") -> dict[str, Any]:
    """Inputs for ogloszenie / przypomnienie (prompts/<akcja>.md). Lokal numbers only, no owners."""
    b = db.row("SELECT ulica, numer, kod_pocztowy, miasto FROM crm.budynek WHERE id = %s", (p["budynek_id"],))
    adres = f"{b['ulica']} {b['numer']}, {b['kod_pocztowy']} {b['miasto']}" if b else p["budynek"]
    a = _administrator(p)
    start, koniec = p["start_plan"], p["koniec_plan"]
    dzien_przed = _d(start - timedelta(days=1)) if start else ""
    common: dict[str, Any] = {
        "projekt": {"kod": p["kod"], "nazwa": p["nazwa"], "wspolnota": p["wspolnota"], "adres_budynku": adres},
        "piony": koszt.piony_of(p) or sorted({r["pion"] for r in rows}),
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


# --- companies and the board ---------------------------------------------------------------

def _company(k: Mapping[str, Any]) -> drafts.Recipient:
    return (k["email"], {"firma": k["nazwa"], "osoba_kontaktowa": k["osoba_kontaktowa"] or "Szanowni Państwo",
                         drafts.NAME: k["nazwa"], drafts.ROLE: k["typ"]})


def chosen_companies(pid: int, tor: str | None, inspector: bool) -> list[dict[str, Any]]:
    """The companies chosen on the project: the step's own contractor track first (all contractor tracks
    for a step without one), or the inspector. An inspector picked by hand (a `pola` field named
    `inspektor`) is found in the register by name."""
    rows = db.rows("SELECT o.tor, k.id, k.typ, k.nazwa, k.email, k.osoba_kontaktowa FROM app.oferta o "
                   "JOIN crm.kontrahent k ON k.id = o.kontrahent_id "
                   "WHERE o.projekt_id = %s AND o.wybrana AND o.status <> 'odrzucona' ORDER BY o.tor NULLS LAST, o.id",
                   (pid,))
    rows = [r for r in rows if (koszt.is_inspector(r["tor"]) or r["typ"] == "inspektor nadzoru") == inspector]
    if not inspector and tor:
        rows = [r for r in rows if (r["tor"] or "") == tor] or rows
    if inspector and not rows:
        names = [str((s["dane"] or {}).get("inspektor")) for s in db.rows(
            "SELECT dane FROM app.krok_projektu WHERE projekt_id = %s AND usunieto IS NULL AND dane ? 'inspektor'",
            (pid,))]
        rows = [r for n in names for r in db.rows(
            "SELECT id, typ, nazwa, email, osoba_kontaktowa FROM crm.kontrahent "
            "WHERE typ = 'inspektor nadzoru' AND %s ILIKE '%%' || nazwa || '%%'", (n,))][:1]
    seen: set[int] = set()
    return [r for r in rows if not (r["id"] in seen or seen.add(r["id"]))]  # type: ignore[func-returns-value]


def recipients(projekt: Mapping[str, Any], krok: Mapping[str, Any], cfg: Mapping[str, Any],
               draft: Mapping[str, Any] | None = None) -> list[drafts.Recipient]:
    """Everyone the step writes to, except owners (they go in BCC, see owner_addresses)."""
    out: list[drafts.Recipient] = []
    for role in cfg["do"]:
        if role == "zarzad":
            out += drafts.zarzad_recipients(projekt["wspolnota_id"])
        elif role == "wykonawcy":
            ids = ((draft or {}).get("zalaczniki") or {}).get("kontrahenci") or []
            out += [_company(k) for k in oferty.kontrahenci(ids) if k["email"]]
        elif role in ("wykonawca", "inspektor"):
            out += [_company(k) for k in chosen_companies(projekt["id"], krok.get("tor"), role == "inspektor")
                    if k["email"]]
    return out


def owner_addresses(pid: int, akcja: str) -> list[str]:
    return addresses(target(lokale(pid), akcja))


# --- signing (odpowiedzi: podpis, podpis_osobiscie) -----------------------------------------

def parties(projekt: Mapping[str, Any], krok: Mapping[str, Any], cfg: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The parties whose signed copy the step waits for: the board as one party, each company as one."""
    out: list[dict[str, Any]] = []
    for role in cfg["do"]:
        if role == "zarzad":
            out.append({"klucz": "zarzad", "nazwa": f"Zarząd {drafts.short_wspolnota(projekt['wspolnota'])}",
                        "adresy": {a.lower() for a, _ in drafts.zarzad_recipients(projekt["wspolnota_id"])}})
        elif role in ("wykonawca", "inspektor"):
            for k in chosen_companies(projekt["id"], krok.get("tor"), role == "inspektor"):
                out.append({"klucz": f"k{k['id']}", "nazwa": k["nazwa"], "adresy": {(k["email"] or "").lower()}})
    return out


def signatures(kid: int) -> dict[str, Any]:
    """What is in: {"strony": {party key: event}, "osobiscie": the latest in-person event or None}."""
    rows = db.rows("SELECT typ, aktor, czas, dane FROM app.zdarzenie WHERE krok = %s "
                   "AND typ IN ('podpis_otrzymany', 'podpis_osobiscie') ORDER BY id", (str(kid),))
    return {"strony": {(r["dane"] or {}).get("klucz"): r for r in rows if r["typ"] == "podpis_otrzymany"},
            "osobiscie": next((r for r in reversed(rows) if r["typ"] == "podpis_osobiscie"), None)}


def attach_signed(aktor: str, kid: int, email_id: int, klucz: str) -> str:
    """A reply carrying a signed copy: its files go to the step, the party is marked as signed."""
    s = step(kid, "email")
    p = project(s["projekt_id"])
    party = next((x for x in parties(p, s, s["bloki"]["email"]) if x["klucz"] == klucz), None)
    if party is None:
        raise projects.ActionError("Wybierz stronę, która odesłała podpisany egzemplarz.")
    with db.tx(aktor, "Podpisany egzemplarz") as conn:
        e = conn.execute("SELECT id, pliki, status FROM app.email_przychodzacy WHERE id = %s FOR UPDATE",
                         (email_id,)).fetchone()
        if e is None or e["status"] != "nowy":
            raise projects.ActionError("Ta wiadomość jest już przypisana albo zignorowana.")
        conn.execute("UPDATE app.email_przychodzacy SET status = 'przypisany', projekt_id = %s, krok_id = %s "
                     "WHERE id = %s", (s["projekt_id"], kid, email_id))
        if e["pliki"]:
            conn.execute("UPDATE app.plik SET projekt_id = %s, krok = %s WHERE id = ANY(%s)",
                         (s["projekt_id"], str(kid), list(e["pliki"])))
        events.log_event(conn, s["projekt_id"], "podpis_otrzymany", aktor, krok=kid,
                         dane={"klucz": klucz, "strona": party["nazwa"], "email_id": email_id})
        projects._touch(conn, s, aktor)
    return f"Dołączono podpisany egzemplarz: {party['nazwa']}."


def signed_in_person(aktor: str, kid: int, nazwa: str, mime: str, data: bytes, kiedy: str, miejsce: str) -> str:
    """In-person signing: the scan goes to the step's files with the date and place of signing."""
    try:
        when = date.fromisoformat(kiedy.strip())
    except ValueError:
        raise projects.ActionError("Podaj datę podpisania.") from None
    if not miejsce.strip():
        raise projects.ActionError("Podaj miejsce podpisania.")
    projects.add_file(aktor, kid, nazwa, mime, data)
    s = step(kid)
    with db.tx(aktor, "Podpis osobiście") as conn:
        events.log_event(conn, s["projekt_id"], "podpis_osobiscie", aktor, krok=kid,
                         dane={"data": when.strftime("%d.%m.%Y"), "miejsce": miejsce.strip(), "plik": nazwa})
    return f"Dołączono skan podpisany {when:%d.%m.%Y} ({miejsce.strip()})."


# --- the block's context ---------------------------------------------------------------------

@register("email")
def context(projekt: dict[str, Any], krok: dict[str, Any], cfg: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    kid, akcja = krok["id"], cfg.get("szkic_ai") or PLAIN
    szkic = drafts.latest(kid)
    do_mieszkancow = cfg["do"] == ["mieszkancy"]
    ctx: dict[str, Any] = {"url": f"/bloki/{kid}/email", "akcja": akcja, "szkic": szkic, "bcc": do_mieszkancow,
                           "wyslane": oferty.sent_view(kid), "co_usunac": CO_USUNAC, "sposob": SPOSOB}
    if do_mieszkancow:
        cel = target(lokale(projekt["id"]), akcja)
        n = len(addresses(cel))
        ctx.update(cel=cel, bez_emaila=[r for r in cel if not r["email"]],
                   adresaci=[f"{n} {'właściciela' if n == 1 else 'właścicieli'} w kopii ukrytej (BCC)"])
    else:
        ctx["adresaci"] = [drafts.who(a, v) for a, v in recipients(projekt, krok, cfg, szkic)]
    if "wykonawcy" in cfg["do"] and not szkic:
        typ = oferty.kontrahent_typ(krok.get("tor"))
        ctx["firmy"] = oferty.companies(typ)
        ctx["firmy_etykieta"] = "Inspektorzy nadzoru" if typ == "inspektor nadzoru" else "Wykonawcy"
    if akcja == "notatka_faktura":
        ctx["faktury"] = db.rows("SELECT id, numer FROM app.faktura WHERE projekt_id = %s ORDER BY data, id",
                                 (projekt["id"],))
    if szkic:
        extra = szkic.get("zalaczniki") or {}
        podpis = {"podpis": stairwell_signature(projekt, user["name"])}
        ctx["tekst_klatka"] = drafts.fill(extra.get("tekst_klatka") or "", podpis)
        ctx["tekst_aplikacja"] = drafts.fill(extra.get("tekst_aplikacja") or "", podpis)
    if cfg.get("odpowiedzi") == "oferty":
        targets = oferty.offer_targets()
        offers = oferty.project_offers(projekt["id"], krok.get("tor"))
        cmp = oferty.compare_offers(offers, money.area_by_pion(oferty.register_lokale(projekt["id"])))
        ctx.update(emaile=oferty.inbox_view(targets), cele=targets, porownanie=oferty.comparison_view(cmp))
    if cfg.get("odpowiedzi") == "podpis" or cfg.get("podpis_osobiscie"):
        got = signatures(kid)
        strony = [{**x, "otrzymano": got["strony"].get(x["klucz"])} for x in parties(projekt, krok, cfg)]
        emaile = oferty.new_emails() if cfg.get("odpowiedzi") == "podpis" else []
        for e in emaile:
            sender = parseaddr(e["od"])[1].lower()
            e["strona"] = next((x["klucz"] for x in strony if sender in x["adresy"]), "")
        ctx.update(strony=strony, osobiscie=got["osobiscie"], podpis_emaile=emaile,
                   komplet=bool(got["osobiscie"]) or (bool(strony) and all(x["otrzymano"] for x in strony)))
    return ctx


# --- drafts --------------------------------------------------------------------------------

def plain_template(p: Mapping[str, Any], s: Mapping[str, Any]) -> tuple[str, str]:
    """A plain template for a step without szkic_ai: the step's goal in a short letter."""
    body = ["Szanowni Państwo,", "", (s.get("opis") or s["nazwa"]).strip(), "", f"Dotyczy: {p['nazwa']}.", "",
            "Z poważaniem", "{podpis}"]
    return f"{s['nazwa']} – {p['nazwa']}", "\n".join(body)


def _ai_inputs(aktor: str, akcja: str, p: Mapping[str, Any], s: Mapping[str, Any], form: Mapping[str, Any],
               firms: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(AI inputs, extras kept on the draft) for the step's action. Raises ActionError in Polish."""
    pid = p["id"]
    if akcja == "zapytanie_ofertowe":
        with db.connection() as conn:
            today = events.demo_today(conn)
        return oferty.inquiry_inputs(projekt=p, adres=oferty.building_address(p["budynek_id"]),
                                     lokale=oferty.register_lokale(pid), firmy=[f["nazwa"] for f in firms],
                                     tor=s["tor"], termin_ofert=today + timedelta(days=TERMIN_OFERT_DNI),
                                     start_plan=p["start_plan"]), {}
    if akcja == "podsumowanie_ofert":
        offers = oferty.project_offers(pid, s["tor"])
        if not offers:
            raise projects.ActionError("Brak ofert do podsumowania.")
        cmp = oferty.compare_offers(offers, money.area_by_pion(oferty.register_lokale(pid)))
        return oferty.summary_inputs(p, s["tor"], offers, cmp), {"oferty": [o["id"] for o in offers], "cmp": cmp}
    if akcja == "rozbieznosci":
        with db.connection() as conn:
            rows = koszt.lokale_rows(conn, pid)
            oferta = koszt.chosen_offer(conn, pid, inspector=False)
        scope = koszt.compute_scope(rows, (oferta["dane"] or {}) if oferta else None, no_offer="")
        if oferta is None or not scope.rozbieznosci:
            raise projects.ActionError("Brak rozbieżności między wybraną ofertą a rejestrem.")
        return {
            "projekt": {"kod": p["kod"], "nazwa": p["nazwa"], "wspolnota": p["wspolnota"], "adres_budynku": p["budynek"]},
            "firma": oferta["firma"],
            "rozbieznosci": [{"pion": d.pion, "m2_ewidencja": koszt.fmt(d.m2_ewidencja) or "brak w ewidencji",
                              "m2_oferta": koszt.fmt(d.m2_oferta) or "brak w ofercie",
                              "roznica": koszt.fmt_signed(d.roznica), "proponowane_m2": koszt.fmt(d.m2_ewidencja) or ""}
                             for d in scope.rozbieznosci],
            "propozycja": "Przyjąć powierzchnię z ewidencji.",
            "termin_odpowiedzi": "",
        }, {}
    if akcja == "pismo_umowa":
        with db.tx(aktor, "Pismo przewodnie") as conn:
            c = koszt.contract(conn, p, s)
            koszt.ensure_umowa(conn, aktor, s, c)   # the contract row KSeF invoices are matched to
            return koszt.pismo_inputs(p, c), {}
    if akcja in ("ogloszenie", "przypomnienie"):
        if p["start_plan"] is None:
            raise projects.ActionError("Data startu musi być ustalona: wpisz datę startu robót i zapisz.")
        rows = lokale(pid)
        cel = target(rows, akcja)
        if not cel:
            raise projects.ActionError("Wszystkie lokale odpowiedziały." if akcja == "przypomnienie"
                                       else "Projekt nie ma lokali w zakresie.")
        return residents_inputs(akcja, p, rows, co_usunac=str(form.get("co_usunac") or CO_USUNAC),
                                sposob=str(form.get("sposob") or SPOSOB)), {"lokale": [x["numer_lokalu"] for x in cel]}
    if akcja == "notatka_faktura":
        fid = str(form.get("faktura_id") or "")
        f = db.row(koszt.INVOICES_SQL.format(extra="AND f.id = %s"), (pid, int(fid) if fid.isdigit() else 0))
        if f is None:
            raise projects.ActionError("Wybierz fakturę projektu.")
        from app.bloki.rozliczenie import notatka_inputs
        return notatka_inputs(p, f), {"faktura_id": f["id"]}
    raise projects.ActionError("Nieznana akcja AI.")


def prepare(aktor: str, kid: int, form: Mapping[str, Any]) -> str | None:
    """Przygotuj szkic: the AI draft for the step's action (or a plain template), stored for a click."""
    s = step(kid, "email")
    p, cfg = project(s["projekt_id"]), s["bloki"]["email"]
    if drafts.latest(kid):
        raise projects.ActionError("Najpierw wyślij albo odrzuć obecny szkic.")
    akcja = cfg.get("szkic_ai")
    extra: dict[str, Any] = {}
    firms: list[dict[str, Any]] = []
    if "wykonawcy" in cfg["do"]:
        wanted = {int(x) for x in form.get("firmy") or []}
        firms = [f for f in oferty.companies(oferty.kontrahent_typ(s["tor"])) if f["id"] in wanted]
        if not firms:
            raise projects.ActionError("Wybierz co najmniej jedną firmę.")
        extra["kontrahenci"] = [f["id"] for f in firms]

    def store(name: str, temat: str, tresc: str, result: ai.AIResult | None, **more: Any) -> None:
        drafts.create(aktor, projekt_id=p["id"], krok_id=kid, akcja=name, temat=temat, tresc=tresc, result=result,
                      dodatki={**extra, **more})

    if not akcja:
        store(PLAIN, *plain_template(p, s), None)
        return None
    try:
        inputs, more = _ai_inputs(aktor, akcja, p, s, form, firms)
    except projects.ActionError as e:
        if akcja != "pismo_umowa":
            raise
        store(PLAIN, *plain_template(p, s), None)   # no chosen offer on this track: a plain letter instead
        return f"{e} Przygotowano zwykły szablon."
    r = ai.run(akcja, inputs, projekt_id=p["id"], krok_id=kid, aktor=aktor)
    d = r.data or {}
    cmp = more.pop("cmp", None)
    if akcja == "podsumowanie_ofert":
        store(akcja, f"Porównanie ofert – {p['nazwa']}",
              oferty.summary_email(p["nazwa"], s["tor"], oferty.comparison_text(cmp), d), r, **more)
    elif akcja == "ogloszenie":
        store(akcja, d.get("temat_email") or "", d.get("tresc_email") or "", r,
              tekst_klatka=d.get("tekst_klatka") or "", tekst_aplikacja=d.get("tekst_aplikacja") or "")
    else:
        if akcja != "przypomnienie":
            more.pop("lokale", None)
        store(akcja, d.get("temat") or "", d.get("tresc") or "", r, **more)
    return None if r.ok else (r.message or ai.UNAVAILABLE)


def stairwell_pdf(p: Mapping[str, Any], d: Mapping[str, Any], user_name: str) -> bytes:
    """The notice for the stairwell: the AI's stairwell text, else the email body."""
    text = (d.get("zalaczniki") or {}).get("tekst_klatka") or d.get("tresc_wyslana") or d.get("tresc_szkic") or ""
    text = drafts.fill(text, {"podpis": stairwell_signature(p, user_name)}).strip()
    lines = text.splitlines() or [""]
    if lines[0].strip().upper() == "OGŁOSZENIE":
        lines = lines[1:]
    with db.connection() as conn:
        today = events.demo_today(conn)
    return docs_out.ogloszenie_pdf("OGŁOSZENIE", "\n".join(lines).strip(), wspolnota=p["wspolnota"], data=today)


def decide(aktor: str, user_name: str, kid: int, wid: int, decyzja: str, temat: str, tresc: str) -> str:
    """Wyślij or Odrzuć the step's draft."""
    s = step(kid, "email")
    p, cfg = project(s["projekt_id"]), s["bloki"]["email"]
    d = db.row("SELECT * FROM app.wiadomosc WHERE id = %s", (wid,))
    if d is None or d["krok"] != str(kid):
        raise projects.ActionError("Nie ma takiego szkicu.")
    if decyzja == "odrzuc":
        drafts.reject(aktor, wid)
        return "Szkic odrzucony."
    if decyzja != "wyslij":
        raise HTTPException(400)
    if not tresc.strip():
        raise projects.ActionError("Treść wiadomości jest pusta.")
    files: list[drafts.Attachment] = []
    if cfg.get("zalacznik") == "zalacznik_nr_1":
        files = koszt.annex_attachment(kid)
    elif cfg.get("zalacznik") == "ogloszenie_pdf":
        files = [(f"ogloszenie-{p['kod']}.pdf", koszt.PDF_MIME, stairwell_pdf(p, {**d, "tresc_szkic": tresc}, user_name))]
    if cfg["do"] == ["mieszkancy"]:
        to = owner_addresses(p["id"], d["szablon"])
        drafts.send(aktor, wid, temat=temat, tresc=tresc, recipients=[(a, {}) for a in to], bcc_mode=True,
                    attachments=files)
        return f"Wysłano do {len(to)} {'właściciela' if len(to) == 1 else 'właścicieli'} w kopii ukrytej (BCC)."
    podpis = oferty.signature(aktor)
    to_list = [(a, {**v, "podpis": podpis}) for a, v in recipients(p, s, cfg, d)]
    drafts.send(aktor, wid, temat=temat, tresc=tresc, recipients=to_list, attachments=files)
    return f"Wysłano ({len(to_list)}): " + ", ".join(drafts.who(a, v)["nazwa"] or a for a, v in to_list) + "."


# --- routes ------------------------------------------------------------------------------------

@router.post("/bloki/{kid}/email/przygotuj")
async def przygotuj(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "email")
    form = await request.form()
    data = {"firmy": form.getlist("firmy"), **{k: form.get(k) for k in ("co_usunac", "sposob", "faktura_id")}}
    return run(request, s, lambda: prepare(user["login"], kid, data))


@router.post("/bloki/{kid}/email/szkic")
def szkic(request: Request, user: CurrentUser, kid: int, wiadomosc_id: Annotated[int, Form()],
          decyzja: Annotated[str, Form()] = "", temat: Annotated[str, Form()] = "",
          tresc: Annotated[str, Form()] = "") -> Response:
    s = step(kid, "email")
    return run(request, s, lambda: decide(user["login"], user["name"], kid, wiadomosc_id, decyzja, temat, tresc))


@router.get("/bloki/{kid}/email/pdf/{wid}")
def pdf(user: CurrentUser, kid: int, wid: int) -> Response:
    s = step(kid, "email")
    p = project(s["projekt_id"])
    d = db.row("SELECT * FROM app.wiadomosc WHERE id = %s AND krok = %s AND status IN ('szkic', 'przekazana')",
               (wid, str(kid)))
    if d is None:
        raise HTTPException(404, "Nie ma takiego ogłoszenia.")
    return Response(stairwell_pdf(p, d, user["name"]), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="ogloszenie-{p["kod"]}.pdf"'})


@router.get("/bloki/{kid}/email/zalacznik.pdf")
def zalacznik(request: Request, user: CurrentUser, kid: int) -> Response:
    """Annex no. 1 (lokale, m², prices) as it will be attached, for a look before sending."""
    s = step(kid, "email")
    try:
        files = koszt.annex_attachment(kid)
    except projects.ActionError as e:
        return run(request, s, lambda: str(e))
    if not files:
        return run(request, s, lambda: "Załącznik nr 1 dotyczy umowy z wykonawcą.")
    name, mime, data = files[0]
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/bloki/{kid}/email/skrzynka")
def skrzynka(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "email")
    return run(request, s, lambda: oferty.check_inbox(user["login"], s["projekt_id"], kid))


@router.post("/bloki/{kid}/email/analizuj")
def analizuj(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "email")
    return run(request, s, lambda: oferty.analyse_inbox(user["login"], s["projekt_id"], kid))


@router.post("/bloki/{kid}/email/przypisz")
def przypisz(request: Request, user: CurrentUser, kid: int, email_id: Annotated[int, Form()],
             krok_id: Annotated[str, Form()] = "") -> Response:
    s = step(kid, "email")

    def go() -> str:
        done = oferty.assign_email(user["login"], email_id, int(krok_id) if krok_id.strip().isdigit() else None)
        return f"Przypisano ofertę {done['firma']} do {done['projekt_kod']} · {done['krok']}."
    return run(request, s, go)


@router.post("/bloki/{kid}/email/ignoruj")
def ignoruj(request: Request, user: CurrentUser, kid: int, email_id: Annotated[int, Form()]) -> Response:
    s = step(kid, "email")

    def go() -> str:
        oferty.ignore_email(user["login"], email_id, s["projekt_id"], kid)
        return "Wiadomość zignorowana."
    return run(request, s, go)


@router.post("/bloki/{kid}/email/podpis")
def podpis(request: Request, user: CurrentUser, kid: int, email_id: Annotated[int, Form()],
           strona: Annotated[str, Form()] = "") -> Response:
    s = step(kid, "email")
    return run(request, s, lambda: attach_signed(user["login"], kid, email_id, strona))


@router.post("/bloki/{kid}/email/osobiscie")
async def osobiscie(request: Request, user: CurrentUser, kid: int, plik: UploadFile,
                    data: Annotated[str, Form()] = "", miejsce: Annotated[str, Form()] = "") -> Response:
    s = step(kid, "email")
    raw = await plik.read()
    return run(request, s, lambda: signed_in_person(user["login"], kid, plik.filename or "skan.pdf",
                                                    plik.content_type or "", raw, data, miejsce))
