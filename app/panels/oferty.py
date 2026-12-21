"""Panels for inquiries, offers and decisions (APP_SPEC 6.7, 8.1, 9; demo beats 3-4).

- zapytanie (1.2, 1.5): companies of the step's track; the AI drafts the inquiry from the register;
  Wyślij sends one personalised email per company.
- oferty (1.3, 1.6): the inbox (Sprawdź skrzynkę, Analizuj, then Przypisz / Popraw / Ignoruj per
  email), the comparison table computed here in code, and the summary to the zarząd (AI text plus
  the table as plain text).
- decyzja (1.1, 1.4, 1.7): the uchwała for the main line, the chosen offer for a track.

Every AI output is a draft: nothing is sent or assigned without a click. Every write runs in
db.tx(login, reason) and pairs with an app.zdarzenie row. Money and areas are Decimal.
"""

from __future__ import annotations

import imaplib
import math
import re
import smtplib
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from email.utils import parseaddr
from typing import Annotated, Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import Response
from psycopg.types.json import Jsonb

from app import db, drafts, events, mail, money, projects
from app.ai import client as ai
from app.panels import register
from app.web import CurrentUser, flash, redirect

router = APIRouter()

ZAPYTANIE = "zapytanie_ofertowe"
ANALIZA = "analiza_skrzynki"
PODSUMOWANIE = "podsumowanie_ofert"
TERMIN_OFERT_DNI = 7
MAX_TRESC = 4000  # characters of an email body sent to triage
OPEN = ("nie_rozpoczety", "w_toku")
RODZAJE = {"oferta": "oferta", "odpowiedz_zarzadu": "odpowiedź zarządu", "pytanie_mieszkanca": "pytanie mieszkańca",
           "faktura": "faktura", "inne": "inne"}
OFFER_KEYS = ("data", "waznosc", "cena_m2_plyty", "razem_netto", "vat", "razem_brutto", "termin_realizacji",
              "gwarancja_lat", "uwagi")
DASH = "–"


# --- small pure helpers --------------------------------------------------------------------

def kontrahent_typ(tor: str | None) -> str:
    """crm.kontrahent.typ for a step's track: inspector tracks ask inspectors, all others contractors."""
    return "inspektor nadzoru" if tor and "inspektor" in tor.lower() else "wykonawca"


def plural(n: int, one: str, few: str, many: str) -> str:
    """Polish plural: 1 rok, 3 lata, 5 lat; 22 tygodnie, 12 tygodni."""
    if n == 1:
        return f"{n} {one}"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} {few}"
    return f"{n} {many}"


def dec(value: Any) -> Decimal | None:
    """A Decimal from the AI's dot-decimal strings (or an int); None when missing or not a number."""
    if value is None or isinstance(value, (bool, float)):
        return None
    if isinstance(value, str):
        value = value.replace("\u00a0", "").replace(" ", "").replace(",", ".")
        if not value:
            return None
    try:
        return money.to_decimal(value)
    except (money.MoneyError, TypeError):
        return None


def amount(value: Decimal | None, places: int = 2) -> str:
    return DASH if value is None else money.format_amount(value, places)


def signed(value: Decimal) -> str:
    return ("+" if value > 0 else "") + money.format_amount(value)


def first_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    m = re.search(r"\d+", str(value or ""))
    return int(m.group()) if m else None


def parse_date(text: Any) -> date | None:
    """'2027-05-17' or '17.05.2027'; None otherwise."""
    t = str(text or "").strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", t)
        if not m:
            return None
        d, mo, y = (int(x) for x in m.groups())
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def parse_days(text: Any, start: date | None = None) -> int | None:
    """Offer validity in days: '30 dni' -> 30, '2 tygodnie' -> 14, a date -> days from `start`."""
    t = str(text or "").lower()
    if m := re.search(r"(\d+)\s*(tydz|tyg)", t):
        return int(m.group(1)) * 7
    if m := re.search(r"(\d+)\s*(dni|dzie)", t):
        return int(m.group(1))
    until = parse_date(t)
    if until and start and until >= start:
        return (until - start).days
    if m := re.fullmatch(r"\s*(\d+)\s*", t):
        return int(m.group(1))
    return None


def parse_weeks(text: Any) -> int | None:
    """Completion term in weeks: '8 tygodni od przekazania placu budowy' -> 8, '30 dni' -> 5."""
    t = str(text or "").lower()
    if m := re.search(r"(\d+)\s*(tydz|tyg)", t):
        return int(m.group(1))
    if m := re.search(r"(\d+)\s*(dni|dzie)", t):
        return math.ceil(int(m.group(1)) / 7)
    return None


def parse_percent(text: str) -> Decimal | None:
    t = (text or "").strip().rstrip("%").strip()
    if not t:
        return None
    value = dec(t)
    if value is None or not 0 <= value <= 100:
        raise projects.ActionError("Udział właścicieli musi mieścić się w przedziale od 0 do 100%.")
    return value


def is_pdf(f: Mapping[str, Any]) -> bool:
    return (f.get("typ_mime") or "").lower() == "application/pdf" or (f.get("nazwa") or "").lower().endswith(".pdf")


def step_numbers(steps: Iterable[Mapping[str, Any]]) -> dict[int, str]:
    """'1.3' per step id, numbered like the project view: stage, then position within the stage."""
    out: dict[int, str] = {}
    counter: dict[tuple[int, int], int] = {}
    for s in sorted(steps, key=lambda s: (s["projekt_id"], s["etap_nr"], s["kolejnosc"], s["id"])):
        key = (s["projekt_id"], s["etap_nr"])
        counter[key] = counter.get(key, 0) + 1
        out[s["id"]] = f"{s['etap_nr']}.{counter[key]}"
    return out


# --- the register and the inquiry inputs (pure) -------------------------------------------

def scope_summary(lokale: Sequence[money.LokalArea]) -> dict[str, Any]:
    """Piony, lokale with balconies and balcony m² from the register, per pion and in total (Decimal)."""
    by_pion = money.area_by_pion(lokale)
    details = [{"pion": p, "liczba_lokali": sum(1 for lok in lokale if lok.pion == p),
                "lokale": [lok.label for lok in lokale if lok.pion == p], "m2": by_pion[p]}
               for p in sorted(by_pion)]
    return {"piony": sorted(by_pion), "liczba_lokali": len(lokale),
            "m2_razem": sum(by_pion.values(), Decimal(0)), "piony_szczegoly": details}


def inquiry_inputs(*, projekt: Mapping[str, Any], adres: str, lokale: Sequence[money.LokalArea],
                   firmy: Sequence[str], tor: str | None, termin_ofert: date,
                   start_plan: date | None) -> dict[str, Any]:
    """Inputs of zapytanie_ofertowe: scope from the register, dates and company names (no personal data)."""
    s = scope_summary(lokale)
    typ = kontrahent_typ(tor)
    if typ == "inspektor nadzoru":
        pozycje = [{"opis": "Pełnienie funkcji inspektora nadzoru inwestorskiego przy remoncie płyt balkonowych "
                            "(wynagrodzenie ryczałtowe)", "jm": "usł.", "ilosc": "1"}]
    else:
        pozycje = [{"opis": f"Remont płyty balkonowej – pion {d['pion']}", "jm": "m²", "ilosc": str(d["m2"])}
                   for d in s["piony_szczegoly"]]
    return {
        "projekt": {"kod": projekt["kod"], "nazwa": projekt["nazwa"], "wspolnota": projekt["wspolnota"],
                    "adres_budynku": adres},
        "tor": tor or "",
        "rodzaj_firm": typ,
        "zakres": {
            "piony": s["piony"],
            "liczba_lokali": s["liczba_lokali"],
            "m2_razem": str(s["m2_razem"]),
            "piony_szczegoly": [{"pion": d["pion"], "liczba_lokali": d["liczba_lokali"], "lokale": d["lokale"],
                                 "m2": str(d["m2"])} for d in s["piony_szczegoly"]],
            "pozycje": pozycje,
        },
        "terminy": {"termin_ofert": termin_ofert.isoformat(),
                    "realizacja_od": start_plan.isoformat() if start_plan else "", "realizacja_do": ""},
        "firmy": list(firmy),
    }


# --- the comparison table (pure; APP_SPEC 8.1: computed in code, not by the AI) -----------

def offer_m2_by_pion(pozycje: Iterable[Mapping[str, Any]] | None) -> dict[int, Decimal]:
    """The offer's m² per pion: the positions measured in m² that name a pion."""
    out: dict[int, Decimal] = {}
    for p in pozycje or ():
        jm = (p.get("jm") or "").lower().replace("²", "2").replace(" ", "").replace(".", "")
        if jm not in ("m2", "mkw", "m^2"):
            continue
        pion, ilosc = first_int(p.get("pion")), dec(p.get("ilosc"))
        if pion is None or ilosc is None:
            continue
        out[pion] = out.get(pion, Decimal(0)) + ilosc
    return out


def _texts(o: Mapping[str, Any]) -> dict[str, str]:
    d = o.get("dane") or {}
    weeks = o.get("termin_tyg") or parse_weeks(d.get("termin_realizacji"))
    years = o.get("gwarancja_lat") if o.get("gwarancja_lat") is not None else d.get("gwarancja_lat")
    days = o.get("waznosc_dni") or parse_days(d.get("waznosc"), parse_date(d.get("data")))
    return {
        "termin": plural(weeks, "tydzień", "tygodnie", "tygodni") if weeks else (d.get("termin_realizacji") or DASH),
        "gwarancja": plural(int(years), "rok", "lata", "lat") if years else DASH,
        "waznosc": plural(days, "dzień", "dni", "dni") if days else (d.get("waznosc") or DASH),
    }


def compare_offers(offers: Sequence[Mapping[str, Any]], rejestr: Mapping[int, Decimal]) -> dict[str, Any]:
    """One track's offers side by side with the register's m² per pion.

    `offers`: dicts with id, firma, plik_id, wybrana, dane (the APP_SPEC 8.3 fields as read) and the
    parsed waznosc_dni / termin_tyg / gwarancja_lat. The cheapest is by price per m² of slab; when no
    offer states one (an inspector's lump sum), by the net total.
    """
    wiersze: list[dict[str, Any]] = []
    for o in offers:
        d = o.get("dane") or {}
        m2 = offer_m2_by_pion(d.get("pozycje"))
        diffs = money.find_discrepancies(rejestr, m2) if m2 else []
        wiersze.append({
            "oferta_id": o.get("id"), "firma": o.get("firma") or d.get("firma") or DASH,
            "plik_id": o.get("plik_id"), "wybrana": bool(o.get("wybrana")),
            "cena_m2": dec(d.get("cena_m2_plyty")), "netto": dec(d.get("razem_netto")),
            "vat": dec(d.get("vat")), "brutto": dec(d.get("razem_brutto")),
            "m2": m2, "m2_razem": sum(m2.values(), Decimal(0)) if m2 else None,
            "rozbieznosci": {x.pion: x for x in diffs}, "najtansza": False, **_texts(o),
        })
    podstawa = "m2" if any(w["cena_m2"] is not None for w in wiersze) else (
        "netto" if any(w["netto"] is not None for w in wiersze) else None)
    najtansza = None
    if podstawa:
        key = "cena_m2" if podstawa == "m2" else "netto"
        best = min(w[key] for w in wiersze if w[key] is not None)
        for w in wiersze:
            if w[key] == best:
                w["najtansza"] = True
                najtansza = najtansza or w
    piony = sorted(set(rejestr) | {p for w in wiersze for p in w["m2"]})
    return {
        "piony": piony, "rejestr": dict(rejestr), "m2_rejestr": sum(rejestr.values(), Decimal(0)),
        "wiersze": wiersze, "najtansza": najtansza, "podstawa": podstawa,
        "pokaz_piony": any(w["m2"] for w in wiersze),
        "rozbieznosci": [{"firma": w["firma"], "pion": x.pion, "m2_ewidencja": x.m2_ewidencja,
                          "m2_oferta": x.m2_oferta, "roznica": x.roznica}
                         for w in wiersze for x in w["rozbieznosci"].values()],
    }


def cheapest_line(cmp: Mapping[str, Any]) -> str:
    w = cmp["najtansza"]
    if not w:
        return ""
    if cmp["podstawa"] == "m2":
        return f"Najniższa cena za m² płyty: {w['firma']} ({amount(w['cena_m2'])} zł netto)."
    return f"Najniższa cena netto: {w['firma']} ({amount(w['netto'])} zł)."


def discrepancy_lines(cmp: Mapping[str, Any]) -> list[str]:
    out = []
    for x in cmp["rozbieznosci"]:
        oferta = f"{amount(x['m2_oferta'])} m²" if x["m2_oferta"] is not None else "brak w ofercie"
        ewid = f"{amount(x['m2_ewidencja'])} m²" if x["m2_ewidencja"] is not None else "brak w ewidencji"
        out.append(f"{x['firma']}: pion {x['pion']} – oferta {oferta}, ewidencja {ewid} "
                   f"({signed(x['roznica'])} m²).")
    return out


def comparison_view(cmp: Mapping[str, Any]) -> dict[str, Any]:
    """The comparison formatted for the template (offers as columns)."""
    wiersze = cmp["wiersze"]
    oferty = [{"id": w["oferta_id"], "firma": w["firma"], "plik_id": w["plik_id"], "najtansza": w["najtansza"],
               "wybrana": w["wybrana"], "cena_m2": amount(w["cena_m2"]), "netto": amount(w["netto"]),
               "brutto": amount(w["brutto"]), "termin": w["termin"], "gwarancja": w["gwarancja"],
               "waznosc": w["waznosc"]} for w in wiersze]
    piony = []
    if cmp["pokaz_piony"]:
        for pion in cmp["piony"]:
            cells = []
            for w in wiersze:
                diff = w["rozbieznosci"].get(pion)
                cells.append({"m2": amount(w["m2"].get(pion)), "rozne": diff is not None,
                              "roznica": signed(diff.roznica) if diff else ""})
            piony.append({"pion": pion, "rejestr": amount(cmp["rejestr"].get(pion)), "komorki": cells,
                          "rozbieznosc": any(c["rozne"] for c in cells)})
    return {"oferty": oferty, "piony": piony, "pokaz_cene": cmp["podstawa"] == "m2",
            "najtansza": cheapest_line(cmp), "rozbieznosci": discrepancy_lines(cmp),
            "najtansza_etykieta": "najtańsza za m²" if cmp["podstawa"] == "m2" else "najtańsza netto"}


def comparison_text(cmp: Mapping[str, Any]) -> str:
    """The comparison table as plain text for the email (columns separated by |)."""
    piony = cmp["piony"] if cmp["pokaz_piony"] else []
    head = ["Firma", "Cena za m² płyty netto (zł)", *[f"Pion {p} (m²)" for p in piony], "Razem netto (zł)",
            "Razem brutto (zł)", "Termin realizacji", "Gwarancja", "Ważność oferty"]
    lines = [" | ".join(head)]
    if piony:
        lines.append(" | ".join(["Ewidencja", "", *[amount(cmp["rejestr"].get(p)) for p in piony], "", "", "", "", ""]))
    for w in cmp["wiersze"]:
        cells = []
        for p in piony:
            diff = w["rozbieznosci"].get(p)
            cells.append(amount(w["m2"].get(p)) + (f" ({signed(diff.roznica)})" if diff else ""))
        lines.append(" | ".join([w["firma"], amount(w["cena_m2"]), *cells, amount(w["netto"]), amount(w["brutto"]),
                                 w["termin"], w["gwarancja"], w["waznosc"]]))
    extra = [line for line in [cheapest_line(cmp)] if line]
    diffs = discrepancy_lines(cmp)
    if diffs:
        extra += ["Różnice m² względem ewidencji:", *[f"- {d}" for d in diffs]]
    return "\n".join(lines + ([""] + extra if extra else []))


def summary_inputs(projekt: Mapping[str, Any], tor: str | None, offers: Sequence[Mapping[str, Any]],
                   cmp: Mapping[str, Any]) -> dict[str, Any]:
    """Inputs of podsumowanie_ofert: the offers' fields and the code's table; no personal data, no NIP."""
    def s(v: Decimal | None) -> str:
        return "" if v is None else str(v)

    oferty = []
    for o in offers:
        d = o.get("dane") or {}
        oferty.append({"firma": o.get("firma") or d.get("firma") or "", **{k: d.get(k) for k in OFFER_KEYS},
                       "pozycje": [{k: p.get(k) for k in ("opis", "jm", "ilosc", "cena_jedn_netto", "pion")}
                                   for p in d.get("pozycje") or []]})
    return {
        "projekt": {"kod": projekt["kod"], "nazwa": projekt["nazwa"], "wspolnota": projekt["wspolnota"],
                    "piony": sorted(cmp["rejestr"])},
        "tor": tor or "",
        "m2_ewidencja": str(cmp["m2_rejestr"]),
        "oferty": oferty,
        "tabela": [{"firma": w["firma"], "cena_m2_plyty": s(w["cena_m2"]),
                    "m2_wg_pionow": {str(p): str(v) for p, v in sorted(w["m2"].items())},
                    "razem_netto": s(w["netto"]), "razem_brutto": s(w["brutto"]), "termin": w["termin"],
                    "gwarancja": w["gwarancja"], "waznosc": w["waznosc"], "najtansza": w["najtansza"]}
                   for w in cmp["wiersze"]],
        "rozbieznosci": [{"firma": x["firma"], "pion": x["pion"], "m2_ewidencja": s(x["m2_ewidencja"]),
                          "m2_oferta": s(x["m2_oferta"]), "roznica": str(x["roznica"])} for x in cmp["rozbieznosci"]],
    }


def summary_email(projekt_nazwa: str, tor: str | None, table_text: str, data: Mapping[str, Any]) -> str:
    """The email to the zarząd: a short intro, the code's table, then the AI summary sections."""
    track = f" ({tor.lower()})" if tor else ""
    parts = ["Szanowni Państwo,", "", f"przesyłamy porównanie ofert{track} – {projekt_nazwa}.", "", table_text, ""]
    if (data.get("podsumowanie") or "").strip():
        parts += ["Podsumowanie:", data["podsumowanie"].strip(), ""]
    n = data.get("najtansza_cena_m2")
    if n and n.get("firma"):
        parts += [f"Najniższa cena za m² płyty według podsumowania: {n['firma']}, "
                  f"{amount(dec(n.get('cena_m2')))} zł netto.", ""]
    for title, key in (("Różnice w zakresie", "roznice_zakresu"), ("Brakujące informacje", "braki"),
                       ("Ryzyka", "ryzyka")):
        items = [x.strip() for x in data.get(key) or [] if x and x.strip()]
        if items:
            parts += [f"{title}:", *[f"- {x}" for x in items], ""]
    parts += ["Prosimy o informację, którą ofertę wybiera Zarząd.", "", "Z poważaniem", "{podpis}"]
    return "\n".join(parts)


# --- triage (pure) -------------------------------------------------------------------------

def projects_for_triage(targets: Sequence[Mapping[str, Any]], info: Mapping[int, Mapping[str, Any]],
                        firms: Mapping[int, list[dict[str, str]]]) -> list[dict[str, Any]]:
    """The `projekty` input of analiza_skrzynki: open projects with their open oferty steps.

    When some projects have sent inquiries, only those are listed: offers answer an inquiry, and the
    list (so the cache key) stays the same however many other projects exist.
    """
    grouped: dict[int, list[Mapping[str, Any]]] = {}
    for t in targets:
        grouped.setdefault(t["projekt_id"], []).append(t)
    out = []
    for pid, steps in grouped.items():
        i = info.get(pid)
        if i is None:
            continue
        out.append({"kod": i["kod"], "nazwa": i["nazwa"], "wspolnota": i["wspolnota"],
                    "adres_budynku": i["adres_budynku"], "piony": list(i["piony"]), "firmy": firms.get(pid, []),
                    "kroki": [{"nr": s["numer"], "nazwa": s["nazwa"], "typ": "oferty", "tor": s["tor"] or ""}
                              for s in steps]})
    asked = [p for p in out if p["firmy"]]
    return sorted(asked or out, key=lambda p: p["kod"])


def triage_emails(emails: Sequence[Mapping[str, Any]], files: Mapping[int, Mapping[str, Any]]
                  ) -> tuple[list[dict[str, Any]], list[tuple[str, bytes]]]:
    """The `emaile` input (indeks from 1, in the given order) and the PDF attachments as documents."""
    inputs: list[dict[str, Any]] = []
    documents: list[tuple[str, bytes]] = []
    for i, e in enumerate(emails, start=1):
        attached = [files[f] for f in e["pliki"] or [] if f in files]
        received = e.get("otrzymano")
        inputs.append({"indeks": i, "od": e["od"], "temat": e.get("temat") or "",
                       "tresc": (e.get("tresc") or "")[:MAX_TRESC],
                       "otrzymano": received.date().isoformat() if isinstance(received, datetime) else "",
                       "zalaczniki": [f["nazwa"] for f in attached]})
        documents += [(f["nazwa"], bytes(f["dane"])) for f in attached if is_pdf(f) and f.get("dane") is not None]
    return inputs, documents


def resolve_target(item: Mapping[str, Any], targets: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The open oferty step an AI proposal names: by project code, then step number, then step name."""
    kod = (item.get("projekt_kod") or "").strip()
    cands = [t for t in targets if t["projekt_kod"] == kod]
    if not cands:
        return None
    nr = (item.get("krok_nr") or "").strip()
    name = (item.get("krok_nazwa") or "").strip().lower()
    return (next((t for t in cands if t["numer"] == nr), None)
            or next((t for t in cands if name and t["nazwa"].lower() == name), None)
            or (cands[0] if len(cands) == 1 else None))


def apply_triage(data: Mapping[str, Any], emails: Sequence[Mapping[str, Any]],
                 targets: Sequence[Mapping[str, Any]]) -> dict[int, dict[str, Any]]:
    """email id -> klasyfikacja: the AI's proposal plus the resolved projekt_id / krok_id (or None)."""
    by_index = {i: e["id"] for i, e in enumerate(emails, start=1)}
    out: dict[int, dict[str, Any]] = {}
    for item in data.get("emaile") or []:
        eid = by_index.get(item.get("indeks"))
        if eid is None:
            continue
        t = resolve_target(item, targets)
        out[eid] = {**item, "projekt_id": t["projekt_id"] if t else None, "krok_id": t["krok_id"] if t else None}
    return out


def offer_fields_view(d: Mapping[str, Any] | None) -> list[tuple[str, str]]:
    """Key fields of an offer proposal for the inbox list."""
    if not d:
        return []
    t = _texts({"dane": d})
    out = []
    if d.get("cena_m2_plyty"):
        out.append(("Cena za m²", f"{amount(dec(d['cena_m2_plyty']))} zł netto"))
    if d.get("razem_netto"):
        out.append(("Netto", f"{amount(dec(d['razem_netto']))} zł"))
    if d.get("razem_brutto"):
        out.append(("Brutto", f"{amount(dec(d['razem_brutto']))} zł"))
    out += [(label, t[key]) for label, key in (("Termin", "termin"), ("Gwarancja", "gwarancja"),
                                                ("Ważność", "waznosc")) if t[key] != DASH]
    return out


# --- database reads --------------------------------------------------------------------------

def _step(kid: int, typ: str) -> dict[str, Any]:
    s = db.row(f"SELECT {projects.STEP_COLS} FROM app.krok_projektu WHERE id = %s AND usunieto IS NULL", (kid,))
    if s is None or s["typ"] != typ:
        raise HTTPException(404, "Nie ma takiego kroku.")
    return s


def _project(pid: int) -> dict[str, Any]:
    p = db.row(projects.PROJECT_SQL + " AND p.id = %s", (pid,))
    if p is None:
        raise HTTPException(404, "Nie ma takiego projektu.")
    return p


def _back(pid: int, kid: int) -> Response:
    return redirect(f"/projekty/{pid}?krok={kid}")


def register_lokale(pid: int) -> list[money.LokalArea]:
    rows = db.rows(
        "SELECT pl.lokal_id, l.pion, l.numer_lokalu, COALESCE(pl.m2_ewidencja, 0) AS m2 "
        "FROM app.projekt_lokal pl JOIN crm.lokal l ON l.id = pl.lokal_id "
        "WHERE pl.projekt_id = %s AND pl.dotyczy ORDER BY l.pion, l.numer_lokalu", (pid,))
    return [money.LokalArea(lokal_id=r["lokal_id"], pion=r["pion"], m2=r["m2"], numer=str(r["numer_lokalu"]))
            for r in rows]


def building_address(budynek_id: int) -> str:
    b = db.row("SELECT ulica, numer, kod_pocztowy, miasto FROM crm.budynek WHERE id = %s", (budynek_id,))
    return f"ul. {b['ulica']} {b['numer']}, {b['kod_pocztowy']} {b['miasto']}" if b else ""


def companies(typ: str) -> list[dict[str, Any]]:
    return db.rows("SELECT id, nazwa, email, osoba_kontaktowa FROM crm.kontrahent WHERE typ = %s ORDER BY id", (typ,))


def kontrahenci(ids: Iterable[int]) -> list[dict[str, Any]]:
    wanted = [int(i) for i in ids]
    if not wanted:
        return []
    rows = db.rows("SELECT id, typ, nazwa, email, osoba_kontaktowa FROM crm.kontrahent WHERE id = ANY(%s)", (wanted,))
    order = {kid: n for n, kid in enumerate(wanted)}
    return sorted(rows, key=lambda r: order[r["id"]])


def signature(login: str) -> str:
    """{podpis}: the administrator's name for a user linked to crm.administrator, else the user's name."""
    r = db.row("SELECT u.imie_nazwisko, a.imie || ' ' || a.nazwisko AS administrator FROM app.uzytkownik u "
               "LEFT JOIN crm.administrator a ON a.id = u.administrator_id WHERE u.login = %s", (login,))
    return (r["administrator"] or r["imie_nazwisko"]) if r else login


def offer_targets() -> list[dict[str, Any]]:
    """Open oferty steps of live projects: where an incoming offer can go."""
    steps = db.rows(
        "SELECT k.id, k.projekt_id, k.etap_nr, k.kolejnosc, k.nazwa, k.typ, k.tor, k.status, p.kod "
        "FROM app.krok_projektu k JOIN app.projekt p ON p.id = k.projekt_id "
        "WHERE k.usunieto IS NULL AND p.usunieto IS NULL")
    numbers = step_numbers(steps)
    out = [{"krok_id": s["id"], "projekt_id": s["projekt_id"], "projekt_kod": s["kod"], "numer": numbers[s["id"]],
            "nazwa": s["nazwa"], "tor": s["tor"], "label": f"{s['kod']} · {numbers[s['id']]} {s['nazwa']}"}
           for s in steps if s["typ"] == "oferty" and s["status"] in OPEN]
    return sorted(out, key=lambda t: (t["projekt_kod"], [int(x) for x in t["numer"].split(".")]))


def triage_projects(targets: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    pids = sorted({t["projekt_id"] for t in targets})
    if not pids:
        return []
    info = {r["id"]: {**r, "piony": (r["zakres"] or {}).get("wartosci", [])} for r in db.rows(
        "SELECT p.id, p.kod, p.nazwa, p.zakres, w.nazwa AS wspolnota, "
        "       'ul. ' || b.ulica || ' ' || b.numer || ', ' || b.kod_pocztowy || ' ' || b.miasto AS adres_budynku "
        "FROM app.projekt p JOIN crm.wspolnota w ON w.id = p.wspolnota_id JOIN crm.budynek b ON b.id = p.budynek_id "
        "WHERE p.id = ANY(%s)", (pids,))}
    sent = db.rows("SELECT projekt_id, zalaczniki FROM app.wiadomosc WHERE szablon = %s AND status = 'przekazana' "
                   "AND projekt_id = ANY(%s) ORDER BY id", (ZAPYTANIE, pids))
    asked: dict[int, list[int]] = {}
    for w in sent:
        for kid in (w["zalaczniki"] or {}).get("kontrahenci") or []:
            if kid not in asked.setdefault(w["projekt_id"], []):
                asked[w["projekt_id"]].append(kid)
    names = {k["id"]: k for k in kontrahenci({i for ids in asked.values() for i in ids})}
    firms = {pid: [{"nazwa": names[i]["nazwa"], "email": names[i]["email"]} for i in sorted(ids) if i in names]
             for pid, ids in asked.items()}
    return projects_for_triage(targets, info, firms)


def _files(ids: Iterable[int], with_data: bool = False) -> dict[int, dict[str, Any]]:
    wanted = sorted({int(i) for i in ids})
    if not wanted:
        return {}
    cols = "id, nazwa, typ_mime, rozmiar" + (", dane" if with_data else "")
    return {f["id"]: f for f in db.rows(f"SELECT {cols} FROM app.plik WHERE id = ANY(%s) AND usunieto IS NULL",
                                        (wanted,))}


def new_emails() -> list[dict[str, Any]]:
    return db.rows("SELECT id, od, temat, tresc, otrzymano, pliki, klasyfikacja FROM app.email_przychodzacy "
                   "WHERE status = 'nowy' ORDER BY id")


def inbox_view(targets: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    emails = new_emails()
    files = _files(f for e in emails for f in e["pliki"] or [])
    by_krok = {t["krok_id"]: t for t in targets}
    out = []
    for e in emails:
        k = e["klasyfikacja"] or {}
        cel = by_krok.get(k.get("krok_id"))
        out.append({
            "id": e["id"], "od": e["od"], "temat": e["temat"] or "(bez tematu)", "otrzymano": e["otrzymano"],
            "pliki": [files[f] for f in e["pliki"] or [] if f in files],
            "propozycja": None if not k else {
                "rodzaj": RODZAJE.get(k.get("rodzaj") or "", k.get("rodzaj") or ""), "firma": k.get("firma") or "",
                "uzasadnienie": k.get("uzasadnienie") or "", "projekt_kod": k.get("projekt_kod") or "",
                "krok_nr": k.get("krok_nr") or ""},
            "cel": cel, "pola": offer_fields_view(k.get("oferta")),
        })
    return out


def project_offers(pid: int, tor: str | None) -> list[dict[str, Any]]:
    return db.rows(
        "SELECT o.id, o.kontrahent_id, k.nazwa AS firma, o.data, o.plik_id, o.dane, o.waznosc_dni, o.termin_tyg, "
        "       o.gwarancja_lat, o.wybrana "
        "FROM app.oferta o JOIN crm.kontrahent k ON k.id = o.kontrahent_id "
        "WHERE o.projekt_id = %s AND o.tor IS NOT DISTINCT FROM %s AND o.status <> 'odrzucona' ORDER BY o.id",
        (pid, tor))


def _sent_view(krok_id: int, akcja: str) -> list[dict[str, Any]]:
    rows = drafts.sent(krok_id, akcja)
    firms = {k["id"]: k for k in kontrahenci(
        {i for w in rows for i in (w["zalaczniki"] or {}).get("kontrahenci") or []})}
    out = []
    for w in rows:
        ids = (w["zalaczniki"] or {}).get("kontrahenci") or []
        lista = [{"nazwa": firms[i]["nazwa"], "rola": firms[i]["typ"], "adres": firms[i]["email"] or ""}
                 for i in ids if i in firms] or drafts.named(w["do_adres"])
        who = ", ".join(a["nazwa"] or a["adres"] for a in lista) or (w["do_adres"] or "")
        out.append({"kiedy": w["przekazano"], "do": who, "do_lista": lista, "temat": w["temat"] or ""})
    return out


# --- writes ----------------------------------------------------------------------------------

def check_inbox(aktor: str, pid: int, kid: int) -> str:
    """Sprawdź skrzynkę: fetch unread mail and store it. Our own sent mail (from the demo account) is skipped."""
    try:
        incoming = mail.fetch_unread()
    except mail.MailNotConfigured as e:
        return str(e)
    except (imaplib.IMAP4.error, OSError) as e:
        return f"Nie udało się pobrać poczty: {e}"
    own = (mail.status().get("address") or "").strip().lower()
    new = 0
    with db.tx(aktor, "Sprawdź skrzynkę") as conn:
        for email in incoming:
            if own and email.sender_address == own:
                continue
            if mail.store_incoming(conn, email, aktor) is not None:
                new += 1
        events.log_event(conn, pid, "skrzynka_sprawdzona", aktor, krok=kid,
                         dane={"pobrane": len(incoming), "nowe": new})
    return f"Nowe wiadomości: {new}."


def analyse_inbox(aktor: str, pid: int, kid: int) -> str:
    """Analizuj: analiza_skrzynki over every new email; each proposal is stored, nothing is assigned."""
    emails = new_emails()
    if not emails:
        return "Brak nowych wiadomości."
    files = _files((f for e in emails for f in e["pliki"] or []), with_data=True)
    targets = offer_targets()
    emaile, documents = triage_emails(emails, files)
    result = ai.run(ANALIZA, {"emaile": emaile, "projekty": triage_projects(targets)}, documents=documents,
                    projekt_id=pid, krok_id=kid, aktor=aktor)
    if not result.ok:
        return f"{result.message or ai.UNAVAILABLE}. Przypisz wiadomości ręcznie przez „Popraw”."
    proposals = apply_triage(result.data, emails, targets)
    with db.tx(aktor, "Analiza skrzynki") as conn:
        for eid, k in proposals.items():
            conn.execute("UPDATE app.email_przychodzacy SET klasyfikacja = %s WHERE id = %s AND status = 'nowy'",
                         (Jsonb(k), eid))
        events.log_event(conn, pid, "skrzynka_przeanalizowana", aktor, krok=kid,
                         dane={"emaile": len(emails), "propozycje": len(proposals)}, zrodlo=events.AI)
    return f"Przeanalizowano wiadomości: {len(emails)}. Sprawdź propozycje i przypisz."


def _match_kontrahent(conn: Any, nip: Any, sender: str) -> dict[str, Any] | None:
    digits = re.sub(r"\D", "", str(nip or ""))
    if len(digits) == 10:
        found = conn.execute("SELECT id, nazwa, typ FROM crm.kontrahent "
                             "WHERE regexp_replace(nip, '[^0-9]', '', 'g') = %s", (digits,)).fetchone()
        if found:
            return found
    if sender:
        return conn.execute("SELECT id, nazwa, typ FROM crm.kontrahent WHERE lower(email) = %s",
                            (sender.lower(),)).fetchone()
    return None


def assign_email(aktor: str, email_id: int, krok_id: int | None = None) -> dict[str, Any]:
    """Przypisz / Popraw: store the email's offer on an oferty step (app.oferta + app.oferta_pozycja)."""
    with db.tx(aktor, "Przypisz ofertę") as conn:
        e = conn.execute("SELECT * FROM app.email_przychodzacy WHERE id = %s FOR UPDATE", (email_id,)).fetchone()
        if e is None:
            raise projects.ActionError("Nie ma takiej wiadomości.")
        if e["status"] != "nowy":
            raise projects.ActionError("Ta wiadomość jest już przypisana albo zignorowana.")
        k = e["klasyfikacja"] or {}
        target = krok_id or k.get("krok_id")
        if not target:
            raise projects.ActionError("Wybierz projekt i krok przez „Popraw”.")
        s = conn.execute(f"SELECT {projects.STEP_COLS} FROM app.krok_projektu WHERE id = %s AND usunieto IS NULL "
                         "FOR UPDATE", (target,)).fetchone()
        if s is None or s["typ"] != "oferty":
            raise projects.ActionError("Ofertę można przypisać tylko do kroku z ofertami.")
        fields = k.get("oferta") or {}
        kontrahent = _match_kontrahent(conn, fields.get("nip"), parseaddr(e["od"])[1])
        if kontrahent is None:
            raise projects.ActionError(
                "Nie rozpoznano firmy: NIP-u ani adresu nadawcy nie ma w rejestrze kontrahentów.")
        files = conn.execute("SELECT id, nazwa, typ_mime FROM app.plik WHERE id = ANY(%s) ORDER BY id",
                             (list(e["pliki"] or []),)).fetchall()
        pdf = next((f for f in files if is_pdf(f)), None)
        offer_date = parse_date(fields.get("data")) or e["otrzymano"].date()
        gwarancja = fields.get("gwarancja_lat")
        oid = conn.execute(
            "INSERT INTO app.oferta (projekt_id, kontrahent_id, data, status, plik_id, wpisal, wpisano, gwarancja_lat, "
            "termin_tyg, waznosc_dni, dane, tor, email_id) "
            "VALUES (%s, %s, %s, 'wpisana', %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (s["projekt_id"], kontrahent["id"], offer_date, pdf["id"] if pdf else None, aktor, events.demo_now(conn),
             first_int(gwarancja) if gwarancja not in (None, "", 0) else None,
             parse_weeks(fields.get("termin_realizacji")), parse_days(fields.get("waznosc"), offer_date),
             Jsonb(fields) if fields else None, s["tor"], email_id)).fetchone()["id"]
        for lp, poz in enumerate(fields.get("pozycje") or [], start=1):
            conn.execute("INSERT INTO app.oferta_pozycja (oferta_id, lp, cena_jedn_netto, ilosc_w_ofercie) "
                         "VALUES (%s, %s, %s, %s)", (oid, lp, dec(poz.get("cena_jedn_netto")), dec(poz.get("ilosc"))))
        conn.execute("UPDATE app.email_przychodzacy SET status = 'przypisany', projekt_id = %s, krok_id = %s "
                     "WHERE id = %s", (s["projekt_id"], s["id"], email_id))
        if files:
            conn.execute("UPDATE app.plik SET projekt_id = %s, krok = %s WHERE id = ANY(%s)",
                         (s["projekt_id"], str(s["id"]), [f["id"] for f in files]))
        events.log_event(conn, s["projekt_id"], "oferta_przypisana", aktor, krok=s["id"],
                         dane={"oferta_id": oid, "email_id": email_id, "kontrahent_id": kontrahent["id"],
                               "firma": kontrahent["nazwa"],
                               "poprawiono": bool(krok_id and krok_id != k.get("krok_id"))})
        projects._touch(conn, s, aktor)
        kod = conn.execute("SELECT kod FROM app.projekt WHERE id = %s", (s["projekt_id"],)).fetchone()["kod"]
    return {"oferta_id": oid, "firma": kontrahent["nazwa"], "projekt_kod": kod, "krok": s["nazwa"]}


def ignore_email(aktor: str, email_id: int, pid: int, kid: int) -> None:
    with db.tx(aktor, "Ignoruj wiadomość") as conn:
        e = conn.execute("SELECT id, temat, status FROM app.email_przychodzacy WHERE id = %s FOR UPDATE",
                         (email_id,)).fetchone()
        if e is None or e["status"] != "nowy":
            raise projects.ActionError("Ta wiadomość jest już przypisana albo zignorowana.")
        conn.execute("UPDATE app.email_przychodzacy SET status = 'zignorowany' WHERE id = %s", (email_id,))
        events.log_event(conn, pid, "email_zignorowany", aktor, krok=kid,
                         dane={"email_id": email_id, "temat": e["temat"]})


def save_resolution(aktor: str, kid: int, uchwala_nr: str, uchwala_data: str, udzial: str) -> bool:
    """Decision 1.1: uchwała number and date, owners' share. Returns whether anything changed."""
    nr = uchwala_nr.strip() or None
    when = parse_date(uchwala_data) if uchwala_data.strip() else None
    if uchwala_data.strip() and when is None:
        raise projects.ActionError("Niepoprawna data uchwały.")
    share = parse_percent(udzial)
    with db.tx(aktor, "Decyzja zarządu") as conn:
        s = projects._lock_step(conn, kid)
        p = conn.execute("SELECT uchwala_nr, uchwala_data, udzial_wlascicieli_proc FROM app.projekt WHERE id = %s "
                         "FOR UPDATE", (s["projekt_id"],)).fetchone()
        new = {"uchwala_nr": nr, "uchwala_data": when, "udzial_wlascicieli_proc": share}
        changed = {key: value for key, value in new.items() if p[key] != value}
        if changed:
            conn.execute("UPDATE app.projekt SET uchwala_nr = %s, uchwala_data = %s, udzial_wlascicieli_proc = %s "
                         "WHERE id = %s", (nr, when, share, s["projekt_id"]))
            events.log_event(conn, s["projekt_id"], "projekt_edytowany", aktor, krok=kid,
                             dane={key: (v.isoformat() if isinstance(v, date) else None if v is None else str(v))
                                   for key, v in changed.items()})
        projects._touch(conn, s, aktor)
    return bool(changed)


def choose_offer(aktor: str, kid: int, oferta_id: int) -> str:
    """Decision 1.4 / 1.7: exactly one chosen offer per project and track."""
    with db.tx(aktor, "Wybór oferty") as conn:
        s = projects._lock_step(conn, kid)
        track = conn.execute("SELECT o.id, o.tor, o.status, o.wybrana, k.nazwa FROM app.oferta o "
                             "JOIN crm.kontrahent k ON k.id = o.kontrahent_id "
                             "WHERE o.projekt_id = %s AND o.tor IS NOT DISTINCT FROM %s FOR UPDATE OF o",
                             (s["projekt_id"], s["tor"])).fetchall()
        chosen = next((o for o in track if o["id"] == oferta_id and o["status"] != "odrzucona"), None)
        if chosen is None:
            raise projects.ActionError("Ta oferta nie należy do tego toru.")
        conn.execute("UPDATE app.oferta SET wybrana = (id = %s) WHERE projekt_id = %s AND tor IS NOT DISTINCT FROM %s "
                     "AND wybrana <> (id = %s)", (oferta_id, s["projekt_id"], s["tor"], oferta_id))
        events.log_event(conn, s["projekt_id"], "oferta_wybrana", aktor, krok=kid,
                         dane={"oferta_id": oferta_id, "firma": chosen["nazwa"], "tor": s["tor"]})
        projects._touch(conn, s, aktor)
    return chosen["nazwa"]


# --- shared: the draft box decision ------------------------------------------------------

def _draft(wid: int, kid: int, akcja: str) -> dict[str, Any]:
    d = db.row("SELECT * FROM app.wiadomosc WHERE id = %s", (wid,))
    if d is None or d["krok"] != str(kid) or d["szablon"] != akcja:
        raise HTTPException(404, "Nie ma takiego szkicu.")
    return d


def _decide(request: Request, login: str, wid: int, decyzja: str, temat: str, tresc: str,
            recipients: Any, sent_message: str) -> None:
    """Wyślij or Odrzuć a draft; errors become the flash message. `recipients` is called only on Wyślij."""
    try:
        if decyzja == "odrzuc":
            drafts.reject(login, wid)
            flash(request, "Szkic odrzucony.")
        elif decyzja == "wyslij":
            if not tresc.strip():
                raise projects.ActionError("Treść wiadomości jest pusta.")
            drafts.send(login, wid, temat=temat, tresc=tresc, recipients=recipients())
            flash(request, sent_message)
    except (mail.RecipientRefused, mail.MailNotConfigured, projects.ActionError) as e:
        flash(request, str(e))
    except (smtplib.SMTPException, OSError) as e:
        flash(request, f"Nie udało się wysłać wiadomości: {e}")


# --- zapytanie -------------------------------------------------------------------------------

@register("zapytanie")
def zapytanie_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    typ = kontrahent_typ(krok["tor"])
    szkic = drafts.latest(krok["id"], ZAPYTANIE)
    adresaci = []
    if szkic:
        adresaci = [{"nazwa": k["nazwa"], "rola": k["typ"], "adres": k["email"] or "brak adresu e-mail"}
                    for k in kontrahenci((szkic["zalaczniki"] or {}).get("kontrahenci") or [])]
    return {"url": f"/panel/zapytanie/{krok['id']}", "firmy": companies(typ),
            "etykieta": "Inspektorzy nadzoru" if typ == "inspektor nadzoru" else "Wykonawcy",
            "szkic": szkic, "adresaci": adresaci, "wyslane": _sent_view(krok["id"], ZAPYTANIE)}


@router.post("/panel/zapytanie/{kid}/przygotuj")
def zapytanie_przygotuj(request: Request, user: CurrentUser, kid: int,
                        firmy: Annotated[list[int] | None, Form()] = None) -> Response:
    s = _step(kid, "zapytanie")
    pid = s["projekt_id"]
    wanted = set(firmy or [])
    chosen = [f for f in companies(kontrahent_typ(s["tor"])) if f["id"] in wanted]
    if not chosen:
        flash(request, "Wybierz co najmniej jedną firmę.")
        return _back(pid, kid)
    p = _project(pid)
    with db.connection() as conn:
        today = events.demo_today(conn)
    inputs = inquiry_inputs(projekt=p, adres=building_address(p["budynek_id"]), lokale=register_lokale(pid),
                            firmy=[f["nazwa"] for f in chosen], tor=s["tor"],
                            termin_ofert=today + timedelta(days=TERMIN_OFERT_DNI), start_plan=p["start_plan"])
    result = ai.run(ZAPYTANIE, inputs, projekt_id=pid, krok_id=kid, aktor=user["login"])
    drafts.create(user["login"], projekt_id=pid, krok_id=kid, akcja=ZAPYTANIE, temat=result.data.get("temat") or "",
                  tresc=result.data.get("tresc") or "", result=result,
                  dodatki={"kontrahenci": [f["id"] for f in chosen]})
    if not result.ok:
        flash(request, result.message or ai.UNAVAILABLE)
    return _back(pid, kid)


@router.post("/panel/zapytanie/{kid}/szkic")
def zapytanie_szkic(request: Request, user: CurrentUser, kid: int, wiadomosc_id: Annotated[int, Form()],
                    decyzja: Annotated[str, Form()] = "", temat: Annotated[str, Form()] = "",
                    tresc: Annotated[str, Form()] = "") -> Response:
    s = _step(kid, "zapytanie")
    d = _draft(wiadomosc_id, kid, ZAPYTANIE)
    firms = kontrahenci((d["zalaczniki"] or {}).get("kontrahenci") or [])

    def recipients() -> list[drafts.Recipient]:
        podpis = signature(user["login"])
        return [(k["email"], {"firma": k["nazwa"], "osoba_kontaktowa": k["osoba_kontaktowa"], "podpis": podpis,
                              drafts.ROLE: k["typ"]})
                for k in firms if k["email"]]

    n = len(firms)
    _decide(request, user["login"], wiadomosc_id, decyzja, temat, tresc, recipients,
            f"Wysłano zapytanie do {n} {'firmy' if n == 1 else 'firm'}.")
    return _back(s["projekt_id"], kid)


# --- oferty ----------------------------------------------------------------------------------

@register("oferty")
def oferty_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    targets = offer_targets()
    offers = project_offers(projekt["id"], krok["tor"])
    cmp = compare_offers(offers, money.area_by_pion(register_lokale(projekt["id"])))
    szkic = drafts.latest(krok["id"], PODSUMOWANIE)
    adresaci = drafts.who_all(drafts.zarzad_recipients(projekt["wspolnota_id"])) if szkic else []
    return {"url": f"/panel/oferty/{krok['id']}", "emaile": inbox_view(targets), "cele": targets,
            "porownanie": comparison_view(cmp), "szkic": szkic, "adresaci": adresaci,
            "wyslane": _sent_view(krok["id"], PODSUMOWANIE)}


@router.post("/panel/oferty/{kid}/skrzynka")
def oferty_skrzynka(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "oferty")
    flash(request, check_inbox(user["login"], s["projekt_id"], kid))
    return _back(s["projekt_id"], kid)


@router.post("/panel/oferty/{kid}/analizuj")
def oferty_analizuj(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "oferty")
    flash(request, analyse_inbox(user["login"], s["projekt_id"], kid))
    return _back(s["projekt_id"], kid)


@router.post("/panel/oferty/{kid}/przypisz")
def oferty_przypisz(request: Request, user: CurrentUser, kid: int, email_id: Annotated[int, Form()],
                    krok_id: Annotated[str, Form()] = "") -> Response:
    s = _step(kid, "oferty")
    try:
        done = assign_email(user["login"], email_id, int(krok_id) if krok_id.strip().isdigit() else None)
        flash(request, f"Przypisano ofertę {done['firma']} do {done['projekt_kod']} · {done['krok']}.")
    except projects.ActionError as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/oferty/{kid}/ignoruj")
def oferty_ignoruj(request: Request, user: CurrentUser, kid: int, email_id: Annotated[int, Form()]) -> Response:
    s = _step(kid, "oferty")
    try:
        ignore_email(user["login"], email_id, s["projekt_id"], kid)
        flash(request, "Wiadomość zignorowana.")
    except projects.ActionError as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/oferty/{kid}/podsumuj")
def oferty_podsumuj(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "oferty")
    pid = s["projekt_id"]
    offers = project_offers(pid, s["tor"])
    if not offers:
        flash(request, "Brak ofert do podsumowania.")
        return _back(pid, kid)
    p = _project(pid)
    cmp = compare_offers(offers, money.area_by_pion(register_lokale(pid)))
    result = ai.run(PODSUMOWANIE, summary_inputs(p, s["tor"], offers, cmp), projekt_id=pid, krok_id=kid,
                    aktor=user["login"])
    drafts.create(user["login"], projekt_id=pid, krok_id=kid, akcja=PODSUMOWANIE,
                  temat=f"Porównanie ofert – {p['nazwa']}",
                  tresc=summary_email(p["nazwa"], s["tor"], comparison_text(cmp), result.data), result=result,
                  dodatki={"oferty": [o["id"] for o in offers]})
    if not result.ok:
        flash(request, result.message or ai.UNAVAILABLE)
    return _back(pid, kid)


@router.post("/panel/oferty/{kid}/szkic")
def oferty_szkic(request: Request, user: CurrentUser, kid: int, wiadomosc_id: Annotated[int, Form()],
                 decyzja: Annotated[str, Form()] = "", temat: Annotated[str, Form()] = "",
                 tresc: Annotated[str, Form()] = "") -> Response:
    s = _step(kid, "oferty")
    _draft(wiadomosc_id, kid, PODSUMOWANIE)
    p = _project(s["projekt_id"])

    def recipients() -> list[drafts.Recipient]:
        podpis = signature(user["login"])
        return [(a, {**v, "podpis": podpis}) for a, v in drafts.zarzad_recipients(p["wspolnota_id"])]

    _decide(request, user["login"], wiadomosc_id, decyzja, temat, tresc, recipients,
            "Wysłano porównanie ofert do zarządu.")
    return _back(s["projekt_id"], kid)


# --- decyzja ---------------------------------------------------------------------------------

@register("decyzja")
def decyzja_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    ctx: dict[str, Any] = {"url": f"/panel/decyzja/{krok['id']}", "tor": krok["tor"]}
    if krok["tor"]:
        cmp = compare_offers(project_offers(projekt["id"], krok["tor"]), {})
        ctx["oferty"] = comparison_view(cmp)["oferty"]
        ctx["pokaz_cene"] = cmp["podstawa"] == "m2"
    else:
        share = projekt.get("udzial_wlascicieli_proc")
        ctx["uchwala"] = {"nr": projekt.get("uchwala_nr") or "",
                          "data": projekt["uchwala_data"].isoformat() if projekt.get("uchwala_data") else "",
                          "udzial": "" if share is None else format(share.normalize(), "f").replace(".", ",")}
    return ctx


@router.post("/panel/decyzja/{kid}/uchwala")
def decyzja_uchwala(request: Request, user: CurrentUser, kid: int, uchwala_nr: Annotated[str, Form()] = "",
                    uchwala_data: Annotated[str, Form()] = "", udzial: Annotated[str, Form()] = "",
                    notatka: Annotated[str, Form()] = "") -> Response:
    s = _step(kid, "decyzja")
    try:
        changed = save_resolution(user["login"], kid, uchwala_nr, uchwala_data, udzial)
        if notatka.strip():
            projects.add_comment(user["login"], kid, notatka)
        flash(request, "Zapisano decyzję." if changed or notatka.strip() else "Bez zmian.")
    except projects.ActionError as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/decyzja/{kid}/wybor")
def decyzja_wybor(request: Request, user: CurrentUser, kid: int, oferta_id: Annotated[str, Form()] = "",
                  notatka: Annotated[str, Form()] = "") -> Response:
    s = _step(kid, "decyzja")
    try:
        if not oferta_id.strip().isdigit():
            raise projects.ActionError("Zaznacz wybraną ofertę.")
        firma = choose_offer(user["login"], kid, int(oferta_id))
        if notatka.strip():
            projects.add_comment(user["login"], kid, notatka)
        flash(request, f"Wybrana oferta: {firma}.")
    except projects.ActionError as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)
