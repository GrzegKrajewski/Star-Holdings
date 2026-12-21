"""Money panels (APP_SPEC 5.3, 6.6, 6.7, 10): zakres (2.1, 2.2), umowa (2.3, 2.4), odbior (5.2),
faktura (6.1) and rozdzielnik (6.2-6.4).

Code computes every amount with app.money; AI only drafts the letters (rozbieznosci, pismo_umowa,
notatka_faktura), which wait in the "Szkic AI" box for a click. Every write runs in one db.tx() with
an app.zdarzenie row and starts the step at its first action (projects._touch). Nothing is deleted.

The pure helpers at the top (offer reading, m² rules, numbering, the stored rozdzielnik) have no
database and are unit tested; the builders and routes below read and write through app.db.
"""

from __future__ import annotations

import re
import smtplib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from psycopg.types.json import Jsonb

from app import db, docs_out, drafts, events, ksef, mail, money, projects
from app.ai import client as ai
from app.panels import register
from app.web import CurrentUser, flash, redirect

router = APIRouter()
Conn = psycopg.Connection[Any]
Row = Mapping[str, Any]

GROSZ = Decimal("0.01")
M2_MAX = Decimal("9999.99")  # projekt_lokal m² columns are numeric(6, 2)
STANDARD_VAT = (Decimal(0), Decimal(5), Decimal(8), Decimal(23))
PDF_MIME = "application/pdf"
PDF_NAME = "Zalacznik_nr_1.pdf"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ROZDZIELNIK_STATUS = {"szkic": "do zatwierdzenia", "zatwierdzony": "zatwierdzony",
                      "wyslany": "przekazany do księgowości"}
ActionErrors = (projects.ActionError, money.MoneyError)


# ============================================================================== pure helpers


def to_dec(value: Any) -> Decimal | None:
    """A number from the database, a form or offer JSON ('1 234,50', '615.00', Decimal) -> Decimal.

    Empty or unreadable -> None. A JSON number read back from jsonb arrives as float; its shortest
    text is used, never the binary value.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        value = repr(value)
    text = str(value).replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        result = Decimal(text)
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def fmt(value: Decimal | None, places: int = 2) -> str:
    """Polish display (money.format_amount); '' for a missing value."""
    return "" if value is None else money.format_amount(value, places)


def fmt_signed(value: Decimal) -> str:
    return ("+" if value > 0 else "") + fmt(value)


def fmt_proc(rate: Decimal) -> str:
    """8 -> '8', 8.50 -> '8,5'."""
    return format(rate.normalize(), "f").replace(".", ",")


def m2_input(value: Decimal) -> str:
    """A form value: '4,60' (no thousands separator)."""
    return str(value.quantize(GROSZ, rounding=ROUND_HALF_UP)).replace(".", ",")


def text_pl(value: Decimal | None) -> str:
    """An amount for AI inputs: '12 345,67 zł' with plain spaces."""
    return "" if value is None else fmt(value).replace("\u00a0", " ") + " zł"


def plural(n: int, one: str, few: str, many: str) -> str:
    """Polish plural: 1 rok, 3 lata, 5 lat."""
    if n == 1:
        return f"{n} {one}"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} {few}"
    return f"{n} {many}"


def parse_m2(text: str, label: str) -> Decimal:
    """A form value for m² ('4,6' or '4.60') -> Decimal with two places, half-up. Polish errors."""
    value = to_dec(text)
    if value is None:
        raise projects.ActionError(f"Lokal {label}: wpisz metraż liczbą, np. 4,60.")
    value = value.quantize(GROSZ, rounding=ROUND_HALF_UP)
    if value < 0 or value > M2_MAX:
        raise projects.ActionError(f"Lokal {label}: metraż poza zakresem.")
    return value


def pion_of(value: Any) -> int | None:
    """An offer line's pion: 3, '3' or 'pion 3' -> 3; empty -> None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    found = re.search(r"\d+", str(value))
    return int(found.group()) if found else None


def _is_m2(jm: Any) -> bool:
    unit = str(jm or "").lower().replace(" ", "").replace(".", "")
    return unit in {"m2", "m²", "mkw", "m^2"}


def _is_slab(line: Mapping[str, Any], cena_m2: Decimal | None) -> bool:
    """The slab line is priced per m²: 'Remont płyty balkonowej', or the line at the offer's price per m²."""
    opis = str(line.get("opis") or "").lower()
    price = to_dec(line.get("cena_jedn_netto"))
    same_price = cena_m2 is not None and price == cena_m2
    if _is_m2(line.get("jm")):
        return "płyt" in opis or same_price
    return not line.get("jm") and same_price


def vat_rate(dane: Mapping[str, Any]) -> Decimal:
    """The offer's VAT rate in percent: `stawka_vat` if given, else VAT amount / net (a standard
    rate), else 8 % (renovation of residential buildings)."""
    explicit = to_dec(dane.get("stawka_vat"))
    if explicit is not None and 0 <= explicit <= 100:
        return explicit
    vat, netto = to_dec(dane.get("vat")), to_dec(dane.get("razem_netto"))
    if vat is not None and netto:
        rate = (vat / netto * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        if rate in STANDARD_VAT:
            return rate
    if vat is not None and not netto and vat in STANDARD_VAT[1:]:
        return vat
    return money.DEFAULT_VAT_PROC


@dataclass(frozen=True)
class OfferTerms:
    """What the money needs from an offer's fields (APP_SPEC 8.3)."""

    cena_m2: Decimal | None
    stawka_vat: Decimal
    m2_by_pion: dict[int, Decimal]  # Σ slab lines' quantities per pion
    pozycje: tuple[tuple[int | None, money.OtherPosition], ...] = field(default=())  # (pion, position)

    def other_positions(self, piony: Iterable[int]) -> list[money.OtherPosition]:
        """The non-slab positions for the piony in scope, plus those without a pion (scaffolding)."""
        scope = set(piony)
        return [p for pion, p in self.pozycje if pion is None or pion in scope]


def offer_terms(dane: Mapping[str, Any] | None) -> OfferTerms:
    dane = dane or {}
    lines = [ln for ln in dane.get("pozycje") or [] if isinstance(ln, Mapping)]
    cena = to_dec(dane.get("cena_m2_plyty"))
    slab = [_is_slab(ln, cena) for ln in lines]
    if cena is None:  # no price per m² field: take the slab line's unit price
        cena = next((p for ln, s in zip(lines, slab, strict=True)
                     if s and (p := to_dec(ln.get("cena_jedn_netto"))) is not None), None)
    m2: dict[int, Decimal] = {}
    other: list[tuple[int | None, money.OtherPosition]] = []
    for line, is_slab in zip(lines, slab, strict=True):
        pion, ilosc = pion_of(line.get("pion")), to_dec(line.get("ilosc"))
        if is_slab:
            if pion is not None and ilosc is not None:
                m2[pion] = m2.get(pion, Decimal(0)) + ilosc
            continue
        price = to_dec(line.get("cena_jedn_netto"))
        if ilosc is None or price is None:
            continue
        opis = str(line.get("opis") or "Pozycja")
        if pion is not None:
            opis = f"{opis} – pion {pion}"
        other.append((pion, money.OtherPosition(opis, str(line.get("jm") or ""), ilosc, price)))
    return OfferTerms(cena, vat_rate(dane), m2, tuple(other))


def is_inspector(tor: str | None) -> bool:
    return "inspektor" in (tor or "").lower()


def track_short(tor: str | None) -> str:
    """'Wykonawca' -> 'WYK', 'Inspektor' -> 'INS', 'Wykonawca A' -> 'WYK-A'."""
    words = (tor or "Wykonawca").split()
    return "-".join([words[0][:3].upper(), *(w.upper() for w in words[1:])])


def umowa_numer(kod: str, tor: str | None) -> str:
    return f"UM/{kod}/{track_short(tor)}"


def rozdzielnik_numer(kod: str, n: int) -> str:
    return f"R/{kod}/{n}"


def contracted_m2(lokal: Mapping[str, Any]) -> Decimal:
    """m² of the contract: settled with the zarząd (m2_umowa) when set, else the register."""
    for key in ("m2_umowa", "m2_ewidencja"):
        if lokal.get(key) is not None:
            return Decimal(lokal[key])
    return Decimal(0)


def accepted_m2(lokal: Mapping[str, Any]) -> Decimal:
    """Accepted m² (odbiór): m2_obmiar, else the contract's m²."""
    return Decimal(lokal["m2_obmiar"]) if lokal.get("m2_obmiar") is not None else contracted_m2(lokal)


def by_pion(lokale: Sequence[Row]) -> list[tuple[int, list[Row]]]:
    groups: dict[int, list[Row]] = {}
    for lokal in lokale:
        groups.setdefault(lokal["pion"], []).append(lokal)
    return sorted(groups.items())


def _areas(lokale: Sequence[Row], m2_of: Callable[[Row], Decimal]) -> list[money.LokalArea]:
    return [money.LokalArea(lok["lokal_id"], lok["pion"], m2_of(lok), str(lok["numer_lokalu"]),
                            lok.get("wlasciciel") or "") for lok in lokale]


@dataclass
class Scope:
    """Zakres i koszt (2.1): register m², the chosen offer, the cost and the discrepancies."""

    ewidencja: dict[int, Decimal]  # register m² per pion
    terms: OfferTerms | None
    koszt: money.CostResult | None
    blad: str | None
    rozbieznosci: list[money.PionDiscrepancy]

    @property
    def flagged(self) -> set[int]:
        return {d.pion for d in self.rozbieznosci}


def compute_scope(lokale: Sequence[Row], dane: Mapping[str, Any] | None, *, no_offer: str) -> Scope:
    """Cost (m² of the contract × the offer's price per m² + other positions) and the offer's m² per
    pion against the register. `dane` None: no chosen offer (`no_offer` is the message)."""
    register = money.area_by_pion(_areas(lokale, lambda lok: Decimal(lok["m2_ewidencja"] or 0)))
    if dane is None:
        return Scope(register, None, None, no_offer, [])
    terms = offer_terms(dane)
    found = money.find_discrepancies(register, terms.m2_by_pion) if terms.m2_by_pion else []
    if terms.cena_m2 is None:
        return Scope(register, terms, None, "Wybrana oferta nie ma ceny za m² płyty.", found)
    try:
        koszt = money.compute_cost(_areas(lokale, contracted_m2), terms.cena_m2,
                                   terms.other_positions(register), stawka_vat=terms.stawka_vat)
    except money.MoneyError as e:
        return Scope(register, terms, None, str(e), found)
    return Scope(register, terms, koszt, None, found)


def lump_sum_cost(dane: Mapping[str, Any]) -> money.CostResult | None:
    """An inspector's lump sum: net from `razem_netto` (else its positions), VAT at the offer's rate."""
    terms = offer_terms(dane)
    netto = to_dec(dane.get("razem_netto"))
    positions = ([money.OtherPosition("Wynagrodzenie ryczałtowe", "usł.", Decimal(1), netto)] if netto is not None
                 else [p for _, p in terms.pozycje])
    if not positions:
        return None
    return money.compute_cost([], Decimal(0), positions, stawka_vat=terms.stawka_vat)


def stored_result(rozdzielnik: Row, pozycje: Sequence[Row], udzial_proc: Decimal) -> money.RozdzielnikResult:
    """The rozdzielnik as stored (app.rozdzielnik + rozdzielnik_pozycja), for the page and the XLSX.
    Amounts are never recomputed; only each lokal's share of Σ m² is derived for display."""
    total = sum((Decimal(p["m2"]) for p in pozycje), Decimal(0))
    def share(m2: Decimal) -> Decimal:
        return (m2 / total).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP) if total else Decimal(0)

    rows = tuple(
        money.RozdzielnikRow(
            lokal_id=p["lokal_id"], numer=str(p.get("numer_lokalu") or ""), wlasciciel=p.get("wlasciciel") or "",
            m2=Decimal(p["m2"]), udzial=share(Decimal(p["m2"])),
            kwota_dokladna=Decimal(p["kwota_dokladna"]), kwota=Decimal(p["kwota"]))
        for p in pozycje)
    return money.RozdzielnikResult(
        koszt_brutto=Decimal(rozdzielnik["cena_brutto"] or 0), udzial_wlascicieli_proc=udzial_proc, m2_razem=total,
        rows=rows, cel=Decimal(rozdzielnik["cel"]), suma=Decimal(rozdzielnik["suma"]),
        roznica_fundusz=Decimal(rozdzielnik["roznica_fundusz"]))


def exceptions(faktury: Sequence[Row], lokale: Sequence[Row]) -> list[str]:
    """What the approver checks (6.3): invoice flags, and accepted m² that differ from the contract."""
    found: list[str] = []
    for f in faktury:
        kontrola = f.get("kontrola") or {}
        flags = list(kontrola.get("flagi") or [])
        if not kontrola.get("dopasowana") and not flags:
            flags = ["niezgodna z umową."]
        found += [f"Faktura {f['numer']}: {flag}" for flag in flags]
    for lok in lokale:
        if lok.get("m2_obmiar") is not None and Decimal(lok["m2_obmiar"]) != contracted_m2(lok):
            found.append(f"Lokal {lok['numer_lokalu']}: przyjęto {fmt(Decimal(lok['m2_obmiar']))} m², "
                         f"w umowie {fmt(contracted_m2(lok))} m².")
    return found


def line_gross(line: Mapping[str, Any]) -> Decimal | None:
    """An invoice line's gross for the note: net × (100 + rate) / 100, half-up; 'zw' and the like: net."""
    net = to_dec(line.get("netto"))
    if net is None:
        return None
    rate = to_dec(line.get("stawka_vat"))
    if rate is None:
        return net
    return (net * (100 + rate) / 100).quantize(GROSZ, rounding=ROUND_HALF_UP)


# ============================================================================== database reads

LOKALE_SQL = """
    SELECT pl.lokal_id, pl.dotyczy, pl.m2_ewidencja, pl.m2_umowa, pl.m2_umowa_zrodlo, pl.m2_obmiar,
           l.numer_lokalu, l.pietro, l.pion, o.imie || ' ' || o.nazwisko AS wlasciciel
    FROM app.projekt_lokal pl
    JOIN crm.lokal l      ON l.id = pl.lokal_id
    JOIN crm.wlasciciel o ON o.id = l.wlasciciel_id
    WHERE pl.projekt_id = %s AND pl.dotyczy
    ORDER BY l.pion, l.pietro, l.numer_lokalu
"""

PIONY_SQL = """
    SELECT l.pion, count(*) FILTER (WHERE l.liczba_balkonow > 0) AS z_balkonem
    FROM crm.lokal l JOIN crm.klatka k ON k.id = l.klatka_id
    WHERE k.budynek_id = %s GROUP BY l.pion ORDER BY l.pion
"""

OFFERS_SQL = """
    SELECT o.id, o.kontrahent_id, o.tor, o.dane, o.gwarancja_lat, o.termin_tyg, o.start_od, o.waznosc_dni,
           k.nazwa AS firma, k.nip, k.typ AS typ_firmy
    FROM app.oferta o JOIN crm.kontrahent k ON k.id = o.kontrahent_id
    WHERE o.projekt_id = %s AND o.wybrana AND o.status <> 'odrzucona'
    ORDER BY o.tor NULLS LAST, o.id
"""

CONTRACTS_SQL = """
    SELECT u.id, u.numer, u.wartosc_netto, u.stawka_vat, u.kontrahent_id, k.nip AS nip, w.nip AS nip_nabywcy
    FROM app.umowa u
    JOIN crm.kontrahent k ON k.id = u.kontrahent_id
    JOIN app.projekt p    ON p.id = u.projekt_id
    JOIN crm.wspolnota w  ON w.id = p.wspolnota_id
    WHERE u.projekt_id = %s ORDER BY u.id
"""

INVOICES_SQL = """
    SELECT f.id, f.numer, f.data, f.netto, f.vat, f.brutto, f.linie, f.kontrola, f.plik_id,
           f.dzielona_z_wlascicielami, k.nazwa AS firma, k.nip
    FROM app.faktura f JOIN crm.kontrahent k ON k.id = f.kontrahent_id
    WHERE f.projekt_id = %s {extra} ORDER BY f.data, f.id
"""

POZYCJE_SQL = """
    SELECT rp.lokal_id, rp.m2, rp.kwota_dokladna, rp.kwota, l.numer_lokalu, l.pion,
           o.imie || ' ' || o.nazwisko AS wlasciciel
    FROM app.rozdzielnik_pozycja rp
    JOIN crm.lokal l      ON l.id = rp.lokal_id
    JOIN crm.wlasciciel o ON o.id = l.wlasciciel_id
    WHERE rp.rozdzielnik_id = %s ORDER BY l.pion, l.pietro, l.numer_lokalu
"""

STEP_SQL = "SELECT id, projekt_id, typ, tor, akcja_ai, status FROM app.krok_projektu WHERE id = %s AND usunieto IS NULL"


def _lokale(conn: Conn, pid: int) -> list[dict[str, Any]]:
    return conn.execute(LOKALE_SQL, (pid,)).fetchall()


def _project(conn: Conn, pid: int) -> dict[str, Any]:
    p = conn.execute(projects.PROJECT_SQL + " AND p.id = %s", (pid,)).fetchone()
    if p is None:
        raise projects.ActionError("Nie ma takiego projektu.")
    return p


def _piony(projekt: Row) -> list[int]:
    return sorted({int(x) for x in (projekt.get("zakres") or {}).get("wartosci") or []})


def _step(kid: int, typ: str) -> dict[str, Any]:
    s = db.row(STEP_SQL, (kid,))
    if s is None or s["typ"] != typ:
        raise HTTPException(404, "Nie ma takiego kroku.")
    return s


def _lock(conn: Conn, kid: int) -> dict[str, Any]:
    s = conn.execute(STEP_SQL + " FOR UPDATE", (kid,)).fetchone()
    if s is None:
        raise projects.ActionError("Nie ma takiego kroku.")
    return s


def _back(pid: int, kid: int) -> Response:
    return redirect(f"/projekty/{pid}?krok={kid}")


def _chosen_offer(conn: Conn, pid: int, *, inspector: bool, tor: str | None = None) -> dict[str, Any] | None:
    """The offer marked wybrana on a contractor track (tor without 'Inspektor') or on the inspector track;
    the one on the step's own track first."""
    offers = [o for o in conn.execute(OFFERS_SQL, (pid,)).fetchall()
              if (is_inspector(o["tor"]) or o["typ_firmy"] == "inspektor nadzoru") == inspector]
    same = [o for o in offers if tor and (o["tor"] or "") == tor]
    return (same or offers or [None])[0]


def _last_event(conn: Conn, kid: int, typ: str) -> dict[str, Any] | None:
    return conn.execute("SELECT aktor, czas, dane FROM app.zdarzenie WHERE krok = %s AND typ = %s "
                        "ORDER BY id DESC LIMIT 1", (str(kid), typ)).fetchone()


def _draft_ctx(kid: int, akcja: str, wspolnota_id: int) -> dict[str, Any]:
    recipients = drafts.zarzad_recipients(wspolnota_id)
    wyslane = [{**w, "do_lista": drafts.named(w["do_adres"])} for w in drafts.sent(kid, akcja)]
    return {"szkic": drafts.latest(kid, akcja), "wyslane": wyslane,
            "adresaci": drafts.who_all(recipients)}


def _who(names: Mapping[str, str], event: Row | None) -> dict[str, Any] | None:
    if event is None:
        return None
    return {"kto": names.get(event["aktor"], event["aktor"]), "czas": event["czas"], "dane": event["dane"] or {}}


def _lokal_view(lok: Row) -> dict[str, Any]:
    return {"lokal_id": lok["lokal_id"], "numer": lok["numer_lokalu"], "pietro": lok["pietro"],
            "wlasciciel": lok["wlasciciel"], "m2_ewidencja": fmt(lok["m2_ewidencja"]),
            "m2_umowa": fmt(lok["m2_umowa"]),
            "zrodlo": lok["m2_umowa_zrodlo"] if lok["m2_umowa"] is not None else "rejestr"}


def _cost_view(k: money.CostResult) -> dict[str, Any]:
    return {
        "cena_m2": fmt(k.cena_m2_netto), "stawka": fmt_proc(k.stawka_vat), "m2": fmt(k.m2_razem),
        "piony": [{"pion": p.pion, "lokale": p.liczba_lokali, "m2": fmt(p.m2), "netto": fmt(p.netto)} for p in k.piony],
        "pozycje": [{"opis": p.opis, "jm": p.jm, "ilosc": fmt(p.ilosc), "cena": fmt(p.cena_jedn_netto),
                     "netto": fmt(p.netto)} for p in k.pozycje],
        "netto_plyty": fmt(k.netto_plyty), "netto": fmt(k.netto), "vat": fmt(k.vat), "brutto": fmt(k.brutto),
    }


def _comparison(scope: Scope, lokale: Sequence[Row]) -> list[dict[str, Any]]:
    """Register vs offer m² per pion; the differing piony flagged (check 16)."""
    if scope.terms is None or not scope.terms.m2_by_pion:
        return []
    offer = scope.terms.m2_by_pion
    rows = []
    for pion in sorted(scope.ewidencja.keys() | offer.keys()):
        reg, off = scope.ewidencja.get(pion), offer.get(pion)
        in_pion = [lok for lok in lokale if lok["pion"] == pion]
        rows.append({"pion": pion, "ewidencja": fmt(reg) or "–", "oferta": fmt(off) or "–",
                     "roznica": fmt_signed((off or Decimal(0)) - (reg or Decimal(0))), "flaga": pion in scope.flagged,
                     "uzgodnione": bool(in_pion) and all(lok["m2_umowa"] is not None for lok in in_pion)})
    return rows


# ============================================================================== zakres (2.1, 2.2)


def _settled_sum(rows: Sequence[Row]) -> str:
    """Σ m² agreed with the zarząd (m2_umowa), blank when none is set."""
    settled = [Decimal(r["m2_umowa"]) for r in rows if r["m2_umowa"] is not None]
    return fmt(sum(settled, Decimal(0))) if settled else ""


@register("zakres")
def zakres_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    pid, kid = projekt["id"], krok["id"]
    with db.connection() as conn:
        lokale = _lokale(conn, pid)
        oferta = _chosen_offer(conn, pid, inspector=False)
        piony_budynku = conn.execute(PIONY_SQL, (projekt["budynek_id"],)).fetchall()
        potwierdzono = _last_event(conn, kid, "zakres_potwierdzony")
        uzgodniono = _last_event(conn, kid, "m2_uzgodnione")
    names = projects.names_by_login()
    scope = compute_scope(lokale, (oferta["dane"] or {}) if oferta else None,
                          no_offer="Brak wybranej oferty wykonawcy.")
    wybrane = set(_piony(projekt))
    grupy = [{"pion": pion, "liczba": len(rows), "lokale": [_lokal_view(r) for r in rows],
              "m2_ewidencja": fmt(sum((Decimal(r["m2_ewidencja"] or 0) for r in rows), Decimal(0))),
              "m2_umowa": _settled_sum(rows)}
             for pion, rows in by_pion(lokale)]
    ctx: dict[str, Any] = {
        "rozbieznosci_krok": krok.get("akcja_ai") == "rozbieznosci",
        "piony_budynku": [{**r, "wybrany": r["pion"] in wybrane} for r in piony_budynku],
        "grupy": grupy,
        "liczba_lokali": len(lokale),
        "m2_ewidencja": fmt(sum((Decimal(r["m2_ewidencja"] or 0) for r in lokale), Decimal(0))),
        "m2_umowa": _settled_sum(lokale),
        "oferta": {"firma": oferta["firma"], "tor": oferta["tor"],
                   "cena_m2": fmt(scope.terms.cena_m2) if scope.terms else ""} if oferta else None,
        "koszt": _cost_view(scope.koszt) if scope.koszt else None,
        "koszt_blad": scope.blad,
        "porownanie": _comparison(scope, lokale),
        "flagowane": sorted(scope.flagged),
        "potwierdzono": _who(names, potwierdzono),
        "uzgodniono": _who(names, uzgodniono),
    }
    if potwierdzono and (potwierdzono["dane"] or {}).get("brutto"):
        ctx["potwierdzono"]["brutto"] = fmt(to_dec(potwierdzono["dane"]["brutto"]))
    if ctx["rozbieznosci_krok"]:
        ctx.update(_draft_ctx(kid, "rozbieznosci", projekt["wspolnota_id"]))
        offer_m2 = scope.terms.m2_by_pion if scope.terms else {}
        ctx["do_uzgodnienia"] = [
            {"pion": pion, "m2_ewidencja": fmt(scope.ewidencja.get(pion)), "m2_oferta": fmt(offer_m2.get(pion)),
             "lokale": [{**_lokal_view(r), "m2_input": m2_input(contracted_m2(r))} for r in rows]}
            for pion, rows in by_pion(lokale) if pion in scope.flagged]
    return ctx


def save_piony(aktor: str, kid: int, piony: Sequence[int]) -> bool:
    """Picking piony (check 16): new piony's lokale come from the register with their m²; lokale of
    removed piony get dotyczy = false (never deleted). Returns False when nothing changed."""
    new = sorted(set(piony))
    if not new:
        raise projects.ActionError("Wybierz co najmniej jeden pion.")
    with db.tx(aktor, "Piony projektu") as conn:
        s = _lock(conn, kid)
        p = conn.execute("SELECT id, nazwa, budynek_id, zakres FROM app.projekt WHERE id = %s FOR UPDATE",
                         (s["projekt_id"],)).fetchone()
        known = {r["pion"] for r in conn.execute(PIONY_SQL, (p["budynek_id"],)).fetchall()}
        if not set(new) <= known:
            raise projects.ActionError("Wybrane piony nie należą do budynku.")
        old = _piony(p)
        if old == new:
            return False
        added, removed = sorted(set(new) - set(old)), sorted(set(old) - set(new))
        nazwa = p["nazwa"]
        if old and nazwa.endswith(projects.piony_text(old)):
            nazwa = nazwa[: -len(projects.piony_text(old))] + projects.piony_text(new)
        conn.execute("UPDATE app.projekt SET zakres = %s, nazwa = %s WHERE id = %s",
                     (Jsonb({**(p["zakres"] or {}), "poziom": "pion", "wartosci": new}), nazwa, p["id"]))
        if added:
            conn.execute(
                "INSERT INTO app.projekt_lokal AS pl (projekt_id, lokal_id, dotyczy, m2_ewidencja, gotowosc) "
                "SELECT %s, l.id, l.liczba_balkonow > 0, l.powierzchnia_balkonow_m2, "
                "       CASE WHEN l.liczba_balkonow > 0 THEN 'nie sprawdzono' ELSE 'nie dotyczy' END "
                "FROM crm.lokal l JOIN crm.klatka k ON k.id = l.klatka_id WHERE k.budynek_id = %s AND l.pion = ANY(%s) "
                "ON CONFLICT (projekt_id, lokal_id) DO UPDATE SET dotyczy = EXCLUDED.dotyczy, "
                "  m2_ewidencja = EXCLUDED.m2_ewidencja, "
                "  gotowosc = CASE WHEN EXCLUDED.dotyczy AND pl.gotowosc = 'nie dotyczy' THEN 'nie sprawdzono' "
                "                  ELSE pl.gotowosc END",
                (p["id"], p["budynek_id"], added))
        if removed:
            conn.execute("UPDATE app.projekt_lokal pl SET dotyczy = false FROM crm.lokal l "
                         "WHERE l.id = pl.lokal_id AND pl.projekt_id = %s AND l.pion = ANY(%s) AND pl.dotyczy",
                         (p["id"], removed))
        events.log_event(conn, p["id"], "zakres_zmieniony", aktor, krok=kid,
                         dane={"piony_przed": old, "piony": new, "dodane": added, "usuniete": removed})
        projects._touch(conn, s, aktor)
    return True


def confirm_scope(aktor: str, kid: int) -> money.CostResult:
    with db.tx(aktor, "Potwierdź zakres i koszt") as conn:
        s = _lock(conn, kid)
        projekt = _project(conn, s["projekt_id"])
        lokale = _lokale(conn, projekt["id"])
        oferta = _chosen_offer(conn, projekt["id"], inspector=False)
        scope = compute_scope(lokale, (oferta["dane"] or {}) if oferta else None,
                              no_offer="Brak wybranej oferty wykonawcy: nie ma kosztu do potwierdzenia.")
        if scope.koszt is None or oferta is None:
            raise projects.ActionError(scope.blad or "Brak kosztu do potwierdzenia.")
        k = scope.koszt
        events.log_event(conn, projekt["id"], "zakres_potwierdzony", aktor, krok=kid, dane={
            "piony": sorted(scope.ewidencja), "lokale": len(lokale), "m2": str(k.m2_razem), "oferta_id": oferta["id"],
            "firma": oferta["firma"], "cena_m2": str(k.cena_m2_netto), "stawka_vat": str(k.stawka_vat),
            "netto": str(k.netto), "vat": str(k.vat), "brutto": str(k.brutto), "rozbieznosci": sorted(scope.flagged)})
        projects._touch(conn, s, aktor)
    return k


def settle_m2(aktor: str, kid: int, lokal_ids: Sequence[int], values: Sequence[str]) -> int:
    """2.2: the m² agreed with the zarząd per lokal -> m2_umowa with its source."""
    if not lokal_ids or len(lokal_ids) != len(values):
        raise projects.ActionError("Brak metraży do zapisania.")
    with db.tx(aktor, "Ustalone m²") as conn:
        s = _lock(conn, kid)
        lokale = {lok["lokal_id"]: lok for lok in _lokale(conn, s["projekt_id"])}
        zrodlo = f"uzgodnione z zarządem, {events.demo_today(conn):%d.%m.%Y}"
        saved = []
        for lid, text in zip(lokal_ids, values, strict=True):
            lok = lokale.get(lid)
            if lok is None:
                raise projects.ActionError("Lokal spoza zakresu projektu.")
            m2 = parse_m2(text, str(lok["numer_lokalu"]))
            conn.execute("UPDATE app.projekt_lokal SET m2_umowa = %s, m2_umowa_zrodlo = %s "
                         "WHERE projekt_id = %s AND lokal_id = %s", (m2, zrodlo, s["projekt_id"], lid))
            saved.append({"lokal": lok["numer_lokalu"], "m2": str(m2), "m2_ewidencja": str(lok["m2_ewidencja"])})
        events.log_event(conn, s["projekt_id"], "m2_uzgodnione", aktor, krok=kid,
                         dane={"lokale": saved, "zrodlo": zrodlo})
        projects._touch(conn, s, aktor)
    return len(saved)


@router.post("/panel/zakres/{kid}/piony")
def zakres_piony(request: Request, user: CurrentUser, kid: int,
                 piony: Annotated[list[int] | None, Form()] = None) -> Response:
    s = _step(kid, "zakres")
    try:
        changed = save_piony(user["login"], kid, piony or [])
        flash(request, "Zapisano piony. Lokale i m² pobrano z rejestru." if changed else "Piony bez zmian.")
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/zakres/{kid}/potwierdz")
def zakres_potwierdz(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "zakres")
    try:
        k = confirm_scope(user["login"], kid)
        flash(request, f"Zakres i koszt potwierdzone: {fmt(k.brutto)} zł brutto.")
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/zakres/{kid}/rozbieznosci")
def zakres_rozbieznosci(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "zakres")
    pid = s["projekt_id"]
    with db.connection() as conn:
        projekt = _project(conn, pid)
        lokale = _lokale(conn, pid)
        oferta = _chosen_offer(conn, pid, inspector=False)
    scope = compute_scope(lokale, (oferta["dane"] or {}) if oferta else None, no_offer="")
    if oferta is None or not scope.rozbieznosci:
        flash(request, "Brak rozbieżności między wybraną ofertą a rejestrem.")
        return _back(pid, kid)
    inputs = {
        "projekt": {"kod": projekt["kod"], "nazwa": projekt["nazwa"], "wspolnota": projekt["wspolnota"],
                    "adres_budynku": projekt["budynek"]},
        "firma": oferta["firma"],
        "rozbieznosci": [{"pion": d.pion, "m2_ewidencja": fmt(d.m2_ewidencja) or "brak w ewidencji",
                          "m2_oferta": fmt(d.m2_oferta) or "brak w ofercie", "roznica": fmt_signed(d.roznica),
                          "proponowane_m2": fmt(d.m2_ewidencja) or ""} for d in scope.rozbieznosci],
        "propozycja": "Przyjąć powierzchnię z ewidencji.",
        "termin_odpowiedzi": "",
    }
    result = ai.run("rozbieznosci", inputs, projekt_id=pid, krok_id=kid, aktor=user["login"])
    drafts.create(user["login"], projekt_id=pid, krok_id=kid, akcja="rozbieznosci", temat=result.data.get("temat", ""),
                  tresc=result.data.get("tresc", ""), result=result)
    return _back(pid, kid)


@router.post("/panel/zakres/{kid}/m2")
def zakres_m2(request: Request, user: CurrentUser, kid: int,
              lokal_id: Annotated[list[int] | None, Form()] = None,
              m2: Annotated[list[str] | None, Form()] = None) -> Response:
    s = _step(kid, "zakres")
    try:
        n = settle_m2(user["login"], kid, lokal_id or [], m2 or [])
        flash(request, f"Zapisano ustalone m² ({n} lok.).")
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


def _send_or_reject(request: Request, user: CurrentUser, s: Row, wiadomosc_id: int, decyzja: str, temat: str,
                    tresc: str, attachments: Callable[[], list[drafts.Attachment]] | None = None) -> Response:
    """The draft box's buttons: Wyślij to the zarząd (with attachments) or Odrzuć."""
    pid, kid = s["projekt_id"], s["id"]
    try:
        d = db.row("SELECT krok FROM app.wiadomosc WHERE id = %s", (wiadomosc_id,))
        if d is None or d["krok"] != str(kid):
            raise projects.ActionError("Nie ma takiego szkicu.")
        if decyzja == "odrzuc":
            drafts.reject(user["login"], wiadomosc_id)
            flash(request, "Szkic odrzucony.")
        elif decyzja == "wyslij":
            projekt = db.row("SELECT wspolnota_id FROM app.projekt WHERE id = %s", (pid,))
            recipients = drafts.zarzad_recipients(projekt["wspolnota_id"])
            drafts.send(user["login"], wiadomosc_id, temat=temat, tresc=tresc, recipients=recipients,
                        attachments=attachments() if attachments else [])
            flash(request, f"Wysłano do zarządu ({len(recipients)}).")
        else:
            raise HTTPException(400)
    except (*ActionErrors, mail.RecipientRefused, mail.MailNotConfigured) as e:
        flash(request, str(e))
    except (smtplib.SMTPException, OSError) as e:
        flash(request, f"Nie udało się wysłać wiadomości: {e}")
    return _back(pid, kid)


@router.post("/panel/zakres/{kid}/szkic")
def zakres_szkic(request: Request, user: CurrentUser, kid: int, wiadomosc_id: Annotated[int, Form()],
                 decyzja: Annotated[str, Form()] = "", temat: Annotated[str, Form()] = "",
                 tresc: Annotated[str, Form()] = "") -> Response:
    return _send_or_reject(request, user, _step(kid, "zakres"), wiadomosc_id, decyzja, temat, tresc)


# ============================================================================== umowa (2.3, 2.4)


@dataclass
class Contract:
    inspektor: bool
    numer: str
    oferta: dict[str, Any] | None
    koszt: money.CostResult | None
    blad: str | None
    umowa: dict[str, Any] | None  # the app.umowa row, once created


def _contract(conn: Conn, projekt: Row, krok: Row) -> Contract:
    inspektor = is_inspector(krok.get("tor"))
    tor = krok.get("tor") or ("Inspektor" if inspektor else "Wykonawca")
    numer = umowa_numer(projekt["kod"], tor)
    oferta = _chosen_offer(conn, projekt["id"], inspector=inspektor, tor=krok.get("tor"))
    umowa = conn.execute("SELECT * FROM app.umowa WHERE projekt_id = %s AND numer = %s ORDER BY id LIMIT 1",
                         (projekt["id"], numer)).fetchone()
    if oferta is None:
        return Contract(inspektor, numer, None, None,
                        f"Brak wybranej oferty {'inspektora' if inspektor else 'wykonawcy'}.", umowa)
    if inspektor:
        koszt = lump_sum_cost(oferta["dane"] or {})
        blad = None if koszt else "Oferta inspektora nie ma kwoty netto."
        return Contract(inspektor, numer, oferta, koszt, blad, umowa)
    scope = compute_scope(_lokale(conn, projekt["id"]), oferta["dane"] or {}, no_offer="")
    return Contract(inspektor, numer, oferta, scope.koszt, scope.blad, umowa)


def _ensure_umowa(conn: Conn, aktor: str, s: Row, c: Contract) -> dict[str, Any]:
    """Create the app.umowa row once; keep its value in line with the annex if the cost changed."""
    if c.oferta is None or c.koszt is None:
        raise projects.ActionError(c.blad or "Brak danych do umowy.")
    netto, stawka, kid = c.koszt.netto, c.koszt.stawka_vat, s["id"]
    dane = {"numer": c.numer, "kontrahent_id": c.oferta["kontrahent_id"], "wartosc_netto": str(netto),
            "stawka_vat": str(stawka)}
    row = c.umowa
    if row is None:
        row = conn.execute(
            "INSERT INTO app.umowa (projekt_id, kontrahent_id, numer, data, wartosc_netto, stawka_vat) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
            (s["projekt_id"], c.oferta["kontrahent_id"], c.numer, events.demo_today(conn), netto, stawka)).fetchone()
        events.log_event(conn, s["projekt_id"], "umowa_utworzona", aktor, krok=kid,
                         dane={"umowa_id": row["id"], **dane})
    elif (row["kontrahent_id"], row["wartosc_netto"], row["stawka_vat"]) != (c.oferta["kontrahent_id"], netto, stawka):
        row = conn.execute("UPDATE app.umowa SET kontrahent_id = %s, wartosc_netto = %s, stawka_vat = %s "
                           "WHERE id = %s RETURNING *",
                           (c.oferta["kontrahent_id"], netto, stawka, row["id"])).fetchone()
        events.log_event(conn, s["projekt_id"], "umowa_zmieniona", aktor, krok=kid,
                         dane={"umowa_id": row["id"], **dane})
    projects._touch(conn, s, aktor)
    return row


def _annex(conn: Conn, projekt: Row, c: Contract) -> bytes:
    assert c.koszt is not None and c.oferta is not None
    return docs_out.zalacznik_nr1_pdf(c.koszt, projekt=projekt["nazwa"], wspolnota=projekt["wspolnota"],
                                      wykonawca=c.oferta["firma"], data=events.demo_today(conn), umowa_nr=c.numer)


def _offer_dates(c: Contract, projekt: Row) -> dict[str, str]:
    """Completion, start, warranty and validity as written in the offer (or its columns)."""
    o = c.oferta or {}
    dane = o.get("dane") or {}
    termin = dane.get("termin_realizacji") or (plural(o["termin_tyg"], "tydzień", "tygodnie", "tygodni")
                                               if o.get("termin_tyg") else "")
    lata = dane.get("gwarancja_lat") or o.get("gwarancja_lat")
    start = o.get("start_od") or projekt.get("start_plan")
    waznosc = dane.get("waznosc") or (plural(o["waznosc_dni"], "dzień", "dni", "dni") if o.get("waznosc_dni") else "")
    return {"termin": str(termin or ""), "gwarancja": plural(int(lata), "rok", "lata", "lat") if lata else "",
            "start": start.strftime("%d.%m.%Y") if isinstance(start, date) else "", "waznosc": str(waznosc or "")}


def pismo_inputs(projekt: Row, c: Contract) -> dict[str, Any]:
    """Key terms for the cover letter (no personal data: company, amounts, dates)."""
    assert c.koszt is not None and c.oferta is not None
    k, d = c.koszt, _offer_dates(c, projekt)
    inne = [f"numer umowy: {c.numer}"]
    if not c.inspektor:
        inne += [f"cena za m² płyty: {text_pl(k.cena_m2_netto)} netto",
                 f"powierzchnia płyt razem: {fmt(k.m2_razem)} m²"]
    if c.inspektor and d["start"]:
        inne.append(f"rozpoczęcie: {d['start']}")
    if d["waznosc"]:
        inne.append(f"ważność oferty: {d['waznosc']}")
    return {
        "projekt": {"kod": projekt["kod"], "nazwa": projekt["nazwa"], "wspolnota": projekt["wspolnota"],
                    "piony": _piony(projekt)},
        "wykonawca": {"nazwa": c.oferta["firma"], "nip": c.oferta["nip"]},
        "warunki": {"wartosc_netto": text_pl(k.netto), "stawka_vat": f"{fmt_proc(k.stawka_vat)}%",
                    "wartosc_brutto": text_pl(k.brutto), "termin_realizacji": d["termin"],
                    "gwarancja_lat": d["gwarancja"], "inne": inne},
        "zalaczniki": [] if c.inspektor else ["Załącznik nr 1 – zestawienie lokali i m²"],
        "termin_odpowiedzi": "",
    }


@register("umowa")
def umowa_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    with db.connection() as conn:
        c = _contract(conn, projekt, krok)
    ctx: dict[str, Any] = {
        "inspektor": c.inspektor, "numer": c.numer, "blad": c.blad,
        "oferta": {"firma": c.oferta["firma"], "nip": c.oferta["nip"], "tor": c.oferta["tor"]} if c.oferta else None,
        "koszt": _cost_view(c.koszt) if c.koszt else None,
        "umowa": {"numer": c.umowa["numer"], "netto": fmt(c.umowa["wartosc_netto"]),
                  "stawka": fmt_proc(Decimal(c.umowa["stawka_vat"] or 0)),
                  "data": c.umowa["data"]} if c.umowa else None,
        **_draft_ctx(krok["id"], "pismo_umowa", projekt["wspolnota_id"]),
    }
    if c.inspektor and c.oferta and c.koszt:
        d = _offer_dates(c, projekt)
        ctx["warunki"] = [(label, value) for label, value in (
            ("Firma", c.oferta["firma"]), ("NIP", c.oferta["nip"]),
            ("Wynagrodzenie ryczałtowe netto", f"{fmt(c.koszt.netto)} zł"),
            (f"VAT {fmt_proc(c.koszt.stawka_vat)}%", f"{fmt(c.koszt.vat)} zł"),
            ("Brutto", f"{fmt(c.koszt.brutto)} zł"), ("Rozpoczęcie", d["start"]),
            ("Gwarancja", d["gwarancja"]), ("Ważność oferty", d["waznosc"])) if value]
    return ctx


def _contract_tx(aktor: str, kid: int, reason: str, then: Callable[[Conn, Row, Row, Contract], Any]) -> Any:
    with db.tx(aktor, reason) as conn:
        s = _lock(conn, kid)
        projekt = _project(conn, s["projekt_id"])
        c = _contract(conn, projekt, s)
        _ensure_umowa(conn, aktor, s, c)
        return then(conn, s, projekt, c)


def _annex_only(conn: Conn, s: Row, projekt: Row, c: Contract) -> bytes:
    if c.inspektor:
        raise projects.ActionError("Załącznik nr 1 dotyczy umowy z wykonawcą.")
    return _annex(conn, projekt, c)


def _store_annex(aktor: str) -> Callable[[Conn, Row, Row, Contract], str]:
    """Zapisz w plikach kroku: the annex as an app.plik on the step."""
    def store(conn: Conn, s: Row, projekt: Row, c: Contract) -> str:
        pdf = _annex_only(conn, s, projekt, c)
        nazwa = f"Załącznik nr 1 – {c.numer.replace('/', '-')}.pdf"
        fid = conn.execute(
            "INSERT INTO app.plik (projekt_id, krok, nazwa, typ_mime, rozmiar, dane, dodal, dodano) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (s["projekt_id"], str(s["id"]), nazwa, PDF_MIME, len(pdf), pdf, aktor,
             events.demo_now(conn))).fetchone()["id"]
        events.log_event(conn, s["projekt_id"], "zalacznik_zapisany", aktor, krok=s["id"],
                         dane={"plik_id": fid, "nazwa": nazwa, "umowa": c.numer})
        return nazwa
    return store


@router.get("/panel/umowa/{kid}/zalacznik.pdf")
def umowa_pdf(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "umowa")
    try:
        pdf = _contract_tx(user["login"], kid, "Załącznik nr 1", _annex_only)
    except ActionErrors as e:
        flash(request, str(e))
        return _back(s["projekt_id"], kid)
    return Response(pdf, media_type=PDF_MIME, headers={"Content-Disposition": f'attachment; filename="{PDF_NAME}"'})


@router.post("/panel/umowa/{kid}/zapisz")
def umowa_zapisz(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "umowa")
    try:
        nazwa = _contract_tx(user["login"], kid, "Zapisz Załącznik nr 1", _store_annex(user["login"]))
        flash(request, f"Zapisano w plikach kroku: {nazwa}.")
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/umowa/{kid}/umowa")
def umowa_utworz(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "umowa")
    try:
        c: Contract = _contract_tx(user["login"], kid, "Umowa", lambda conn, s, projekt, c: c)
        flash(request, f"Zapisano umowę {c.numer}.")
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/umowa/{kid}/pismo")
def umowa_pismo(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "umowa")
    pid = s["projekt_id"]
    try:
        inputs = _contract_tx(user["login"], kid, "Pismo przewodnie",
                              lambda conn, s, projekt, c: pismo_inputs(projekt, c))
    except ActionErrors as e:
        flash(request, str(e))
        return _back(pid, kid)
    result = ai.run("pismo_umowa", inputs, projekt_id=pid, krok_id=kid, aktor=user["login"])
    drafts.create(user["login"], projekt_id=pid, krok_id=kid, akcja="pismo_umowa", temat=result.data.get("temat", ""),
                  tresc=result.data.get("tresc", ""), result=result)
    return _back(pid, kid)


def _annex_attachment(kid: int) -> list[drafts.Attachment]:
    with db.connection() as conn:
        s = conn.execute(STEP_SQL, (kid,)).fetchone()
        projekt = _project(conn, s["projekt_id"])
        c = _contract(conn, projekt, s)
        if c.inspektor:
            return []
        if c.koszt is None:
            raise projects.ActionError(c.blad or "Brak danych do Załącznika nr 1.")
        return [(PDF_NAME, PDF_MIME, _annex(conn, projekt, c))]


@router.post("/panel/umowa/{kid}/szkic")
def umowa_szkic(request: Request, user: CurrentUser, kid: int, wiadomosc_id: Annotated[int, Form()],
                decyzja: Annotated[str, Form()] = "", temat: Annotated[str, Form()] = "",
                tresc: Annotated[str, Form()] = "") -> Response:
    return _send_or_reject(request, user, _step(kid, "umowa"), wiadomosc_id, decyzja, temat, tresc,
                           attachments=lambda: _annex_attachment(kid))


# ============================================================================== odbior (5.2)


@register("odbior")
def odbior_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    with db.connection() as conn:
        lokale = _lokale(conn, projekt["id"])
        zapisano = _last_event(conn, krok["id"], "odbior_zapisany")
    names = projects.names_by_login()
    grupy = []
    for pion, rows in by_pion(lokale):
        views = []
        for r in rows:
            umowa = contracted_m2(r)
            views.append({**_lokal_view(r), "m2_umowa": fmt(umowa), "m2_input": m2_input(accepted_m2(r)),
                          "rozne": r["m2_obmiar"] is not None and Decimal(r["m2_obmiar"]) != umowa,
                          "zrodlo": (r["m2_umowa_zrodlo"] or "umowa") if r["m2_umowa"] is not None else "rejestr"})
        grupy.append({"pion": pion, "lokale": views})
    return {"grupy": grupy, "zapisano": _who(names, zapisano),
            "m2_umowa": fmt(sum((contracted_m2(r) for r in lokale), Decimal(0))),
            "m2_przyjete": fmt(sum((accepted_m2(r) for r in lokale), Decimal(0))),
            "rozne": sum(1 for g in grupy for x in g["lokale"] if x["rozne"])}


def save_accepted(aktor: str, kid: int, lokal_ids: Sequence[int], values: Sequence[str]) -> list[int]:
    """5.2: accepted m² per lokal -> m2_obmiar. Returns the lokale whose m² differ from the contract."""
    if not lokal_ids or len(lokal_ids) != len(values):
        raise projects.ActionError("Brak metraży do zapisania.")
    with db.tx(aktor, "Odbiór robót") as conn:
        s = _lock(conn, kid)
        lokale = {lok["lokal_id"]: lok for lok in _lokale(conn, s["projekt_id"])}
        parsed = []
        for lid, text in zip(lokal_ids, values, strict=True):
            lok = lokale.get(lid)
            if lok is None:
                raise projects.ActionError("Lokal spoza zakresu projektu.")
            parsed.append((lok, parse_m2(text, str(lok["numer_lokalu"]))))
        rozne, zmienione = [], 0
        for lok, m2 in parsed:
            if lok["m2_obmiar"] is None or Decimal(lok["m2_obmiar"]) != m2:
                conn.execute("UPDATE app.projekt_lokal SET m2_obmiar = %s WHERE projekt_id = %s AND lokal_id = %s",
                             (m2, s["projekt_id"], lok["lokal_id"]))
                zmienione += 1
            if m2 != contracted_m2(lok):
                rozne.append(lok["numer_lokalu"])
        events.log_event(conn, s["projekt_id"], "odbior_zapisany", aktor, krok=kid,
                         dane={"rozne": rozne, "lokale": len(parsed), "zmienione": zmienione})
        projects._touch(conn, s, aktor)
    return rozne


@router.post("/panel/odbior/{kid}/zapisz")
def odbior_zapisz(request: Request, user: CurrentUser, kid: int,
                  lokal_id: Annotated[list[int] | None, Form()] = None,
                  m2: Annotated[list[str] | None, Form()] = None) -> Response:
    s = _step(kid, "odbior")
    try:
        rozne = save_accepted(user["login"], kid, lokal_id or [], m2 or [])
        tail = f" Inne niż w umowie: lokal {', '.join(map(str, rozne))}." if rozne else ""
        flash(request, "Zapisano m² przyjęte." + tail)
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


# ============================================================================== faktura (6.1)


def _invoice_view(f: Row) -> dict[str, Any]:
    k = f["kontrola"] or {}
    pct = to_dec(k.get("roznica_proc"))
    return {"id": f["id"], "numer": f["numer"], "data": f["data"], "firma": f["firma"], "nip": f["nip"],
            "netto": fmt(f["netto"]), "brutto": fmt(f["brutto"]), "umowa": k.get("umowa"),
            "zgodna": bool(k.get("dopasowana")), "roznica_proc": fmt_signed(pct) if pct else "",
            "flagi": list(k.get("flagi") or []), "dzielona": f["dzielona_z_wlascicielami"], "plik_id": f["plik_id"]}


@register("faktura")
def faktura_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    faktury = db.rows(INVOICES_SQL.format(extra=""), (projekt["id"],))
    return {"faktury": [_invoice_view(f) for f in faktury],
            **_draft_ctx(krok["id"], "notatka_faktura", projekt["wspolnota_id"])}


def load_invoice(aktor: str, kid: int, nazwa: str, raw: bytes) -> str:
    """Parse a KSeF XML, match it to the project's contracts and store it with the file. Raises
    ksef.InvoiceError or projects.ActionError (Polish messages)."""
    if not raw:
        raise projects.ActionError("Plik jest pusty.")
    if len(raw) > projects.MAX_FILE_BYTES:
        raise projects.ActionError("Plik jest większy niż 25 MB.")
    inv = ksef.parse_invoice(raw)
    with db.tx(aktor, "Wczytaj fakturę") as conn:
        s = _lock(conn, kid)
        pid = s["projekt_id"]
        match = ksef.match_contract(inv, conn.execute(CONTRACTS_SQL, (pid,)).fetchall())
        seller = conn.execute(r"SELECT id FROM crm.kontrahent WHERE regexp_replace(nip, '\D', '', 'g') = %s",
                              (inv.seller_nip,)).fetchone()
        if seller is None:
            raise projects.ActionError(f"Wystawcy faktury (NIP {inv.seller_nip or 'brak'}) nie ma w rejestrze firm.")
        if conn.execute("SELECT 1 FROM app.faktura WHERE projekt_id = %s AND kontrahent_id = %s AND numer = %s",
                        (pid, seller["id"], inv.number)).fetchone():
            raise projects.ActionError(f"Faktura {inv.number} jest już wczytana.")
        now = events.demo_now(conn)
        fid = conn.execute(
            "INSERT INTO app.plik (projekt_id, krok, nazwa, typ_mime, rozmiar, dane, dodal, dodano) "
            "VALUES (%s, %s, %s, 'application/xml', %s, %s, %s, %s) RETURNING id",
            (pid, str(kid), nazwa, len(raw), raw, aktor, now)).fetchone()["id"]
        umowa = (match.contract or {}).get("numer")
        kontrola = {"dopasowana": match.matched, "umowa": umowa, "umowa_id": (match.contract or {}).get("id"),
                    "roznica": None if match.difference is None else str(match.difference),
                    "roznica_proc": None if match.difference_pct is None else str(match.difference_pct),
                    "flagi": list(match.flags)}
        row = inv.faktura_row()
        faktura_id = conn.execute(
            "INSERT INTO app.faktura (projekt_id, kontrahent_id, numer, data, rodzaj, netto, vat, brutto, linie, "
            "kontrola, plik_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (pid, seller["id"], row["numer"], row["data"], "KOR" if row["rodzaj"] == "KOR" else "VAT", row["netto"],
             row["vat"], row["brutto"], Jsonb(row["linie"]), Jsonb(kontrola), fid)).fetchone()["id"]
        events.log_event(conn, pid, "faktura_wczytana", aktor, krok=kid, czas=now, dane={
            "faktura_id": faktura_id, "numer": inv.number, "plik_id": fid, "dopasowana": match.matched, "umowa": umowa})
        projects._touch(conn, s, aktor)
    if match.matched:
        return f"Wczytano fakturę {inv.number}: zgodna z umową {umowa}."
    return f"Wczytano fakturę {inv.number}: niezgodna z umową – sprawdź uwagi."


def set_shared(aktor: str, kid: int, faktura_id: int, dzielona: bool) -> None:
    with db.tx(aktor, "Faktura dzielona z właścicielami") as conn:
        s = _lock(conn, kid)
        f = conn.execute("SELECT id, numer, dzielona_z_wlascicielami FROM app.faktura "
                         "WHERE id = %s AND projekt_id = %s FOR UPDATE", (faktura_id, s["projekt_id"])).fetchone()
        if f is None:
            raise projects.ActionError("Nie ma takiej faktury w projekcie.")
        if f["dzielona_z_wlascicielami"] == dzielona:
            return
        conn.execute("UPDATE app.faktura SET dzielona_z_wlascicielami = %s WHERE id = %s", (dzielona, faktura_id))
        events.log_event(conn, s["projekt_id"], "faktura_dzielona", aktor, krok=kid,
                         dane={"faktura_id": faktura_id, "numer": f["numer"], "dzielona": dzielona})
        projects._touch(conn, s, aktor)


def notatka_inputs(projekt: Row, f: Row) -> dict[str, Any]:
    k = f["kontrola"] or {}
    roznica = to_dec(k.get("roznica"))
    brutto = Decimal(f["brutto"]) if f["brutto"] is not None else None
    umowa_brutto = brutto - roznica if brutto is not None and roznica is not None else None
    return {
        "projekt": {"kod": projekt["kod"], "nazwa": projekt["nazwa"], "wspolnota": projekt["wspolnota"]},
        "faktura": {"numer": f["numer"], "data": f["data"].strftime("%d.%m.%Y") if f["data"] else "",
                    "sprzedawca": f["firma"], "nip_sprzedawcy": f["nip"], "kwota_netto": text_pl(f["netto"]),
                    "kwota_brutto": text_pl(brutto),
                    "pozycje": [{"opis": ln.get("opis") or "", "ilosc": ln.get("ilosc") or "", "jm": ln.get("jm") or "",
                                 "wartosc_brutto": text_pl(line_gross(ln))} for ln in f["linie"] or []]},
        "dopasowanie": {"umowa_numer": k.get("umowa") or "",
                        "wartosc_umowy_brutto": text_pl(umowa_brutto),
                        "zgodna": bool(k.get("dopasowana")), "odchylenie_proc": k.get("roznica_proc") or "",
                        "uwagi": list(k.get("flagi") or [])},
        "dzielona_z_wlascicielami": bool(f["dzielona_z_wlascicielami"]),
    }


@router.post("/panel/faktura/{kid}/wczytaj")
async def faktura_wczytaj(request: Request, user: CurrentUser, kid: int, plik: UploadFile) -> Response:
    s = _step(kid, "faktura")
    raw = await plik.read()
    try:
        flash(request, load_invoice(user["login"], kid, plik.filename or "faktura.xml", raw))
    except (*ActionErrors, ksef.InvoiceError) as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/faktura/{kid}/dzielona")
def faktura_dzielona(request: Request, user: CurrentUser, kid: int, faktura_id: Annotated[int, Form()],
                     dzielona: Annotated[str, Form()] = "") -> Response:
    s = _step(kid, "faktura")
    try:
        set_shared(user["login"], kid, faktura_id, bool(dzielona))
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/faktura/{kid}/notatka")
def faktura_notatka(request: Request, user: CurrentUser, kid: int, faktura_id: Annotated[int, Form()]) -> Response:
    s = _step(kid, "faktura")
    pid = s["projekt_id"]
    with db.connection() as conn:
        projekt = _project(conn, pid)
        f = conn.execute(INVOICES_SQL.format(extra="AND f.id = %s"), (pid, faktura_id)).fetchone()
    if f is None:
        flash(request, "Nie ma takiej faktury w projekcie.")
        return _back(pid, kid)
    result = ai.run("notatka_faktura", notatka_inputs(projekt, f), projekt_id=pid, krok_id=kid, aktor=user["login"])
    drafts.create(user["login"], projekt_id=pid, krok_id=kid, akcja="notatka_faktura",
                  temat=result.data.get("temat", ""), tresc=result.data.get("tresc", ""), result=result,
                  dodatki={"faktura_id": faktura_id})
    return _back(pid, kid)


@router.post("/panel/faktura/{kid}/szkic")
def faktura_szkic(request: Request, user: CurrentUser, kid: int, wiadomosc_id: Annotated[int, Form()],
                  decyzja: Annotated[str, Form()] = "", temat: Annotated[str, Form()] = "",
                  tresc: Annotated[str, Form()] = "") -> Response:
    return _send_or_reject(request, user, _step(kid, "faktura"), wiadomosc_id, decyzja, temat, tresc)


# ============================================================================== rozdzielnik (6.2-6.4)


@dataclass
class SplitInputs:
    faktury: list[dict[str, Any]]  # shared with the owners
    koszt_netto: Decimal
    koszt_brutto: Decimal
    udzial: Decimal | None
    lokale: list[dict[str, Any]]

    def rows(self) -> list[money.RozdzielnikLokal]:
        return [money.RozdzielnikLokal(lok["lokal_id"], accepted_m2(lok), str(lok["numer_lokalu"]), lok["wlasciciel"])
                for lok in self.lokale]


def _split_inputs(conn: Conn, projekt: Row) -> SplitInputs:
    faktury = conn.execute(INVOICES_SQL.format(extra="AND f.dzielona_z_wlascicielami"), (projekt["id"],)).fetchall()
    udzial = projekt.get("udzial_wlascicieli_proc")
    return SplitInputs(faktury, sum((Decimal(f["netto"] or 0) for f in faktury), Decimal(0)),
                       sum((Decimal(f["brutto"] or 0) for f in faktury), Decimal(0)),
                       None if udzial is None else Decimal(udzial), _lokale(conn, projekt["id"]))


def _latest_split(conn: Conn, pid: int, *, lock: bool = False) -> dict[str, Any] | None:
    return conn.execute("SELECT * FROM app.rozdzielnik WHERE projekt_id = %s ORDER BY id DESC LIMIT 1"
                        + (" FOR UPDATE" if lock else ""), (pid,)).fetchone()


def _stored(conn: Conn, r: Row, fallback_udzial: Decimal | None) -> money.RozdzielnikResult:
    e = conn.execute("SELECT dane FROM app.zdarzenie WHERE projekt_id = %s AND typ = 'rozdzielnik_obliczony' "
                     "AND dane->>'rozdzielnik_id' = %s ORDER BY id DESC LIMIT 1",
                     (r["projekt_id"], str(r["id"]))).fetchone()
    udzial = to_dec((e["dane"] or {}).get("udzial_proc")) if e else None
    return stored_result(r, conn.execute(POZYCJE_SQL, (r["id"],)).fetchall(),
                         udzial if udzial is not None else (fallback_udzial or Decimal(0)))


@register("rozdzielnik")
def rozdzielnik_panel(projekt: dict[str, Any], krok: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    with db.connection() as conn:
        inp = _split_inputs(conn, projekt)
        r = _latest_split(conn, projekt["id"])
        wynik = _stored(conn, r, inp.udzial) if r else None
    names = projects.names_by_login()
    ctx: dict[str, Any] = {
        "faktury": [_invoice_view(f) for f in inp.faktury], "koszt_brutto": fmt(inp.koszt_brutto),
        "udzial": fmt_proc(inp.udzial) if inp.udzial is not None else None,
        "m2_przyjete": fmt(sum((accepted_m2(lok) for lok in inp.lokale), Decimal(0))), "liczba_lokali": len(inp.lokale),
        "mozna_obliczyc": r is None or r["status"] == "szkic", "r": None,
    }
    if r is not None and wynik is not None:
        ctx["r"] = {
            "id": r["id"], "numer": r["numer"], "status_kod": r["status"], "status": ROZDZIELNIK_STATUS[r["status"]],
            "wiersze": [{"numer": x.label, "wlasciciel": x.wlasciciel, "m2": fmt(x.m2), "udzial": fmt(x.udzial * 100),
                         "kwota": fmt(x.kwota)} for x in wynik.rows],
            "m2": fmt(wynik.m2_razem), "suma": fmt(wynik.suma), "roznica": fmt(wynik.roznica_fundusz),
            "cel": fmt(wynik.cel), "koszt": fmt(wynik.koszt_brutto), "udzial": fmt_proc(wynik.udzial_wlascicieli_proc),
            "obliczyl": names.get(r["obliczyl"], r["obliczyl"]), "obliczono": r["obliczono"],
            "zatwierdzil": names.get(r["zatwierdzil"], r["zatwierdzil"]) if r["zatwierdzil"] else None,
            "zatwierdzono": r["zatwierdzono"], "wyjatki": exceptions(inp.faktury, inp.lokale),
        }
    return ctx


def compute_split(aktor: str, kid: int) -> tuple[str, money.RozdzielnikResult]:
    """6.2: compute and store a new rozdzielnik ('szkic'); the latest one is the one shown."""
    with db.tx(aktor, "Oblicz rozdzielnik") as conn:
        s = _lock(conn, kid)
        projekt = _project(conn, s["projekt_id"])
        latest = _latest_split(conn, projekt["id"], lock=True)
        if latest is not None and latest["status"] != "szkic":
            raise projects.ActionError("Rozdzielnik jest już zatwierdzony; nie można go przeliczyć.")
        inp = _split_inputs(conn, projekt)
        if not inp.faktury:
            raise projects.ActionError(
                "Brak faktur dzielonych z właścicielami: zaznacz je w kroku „Wczytaj fakturę”.")
        if inp.udzial is None:
            raise projects.ActionError("Brak udziału właścicieli w kosztach projektu.")
        wynik = money.compute_rozdzielnik(inp.koszt_brutto, inp.rows(), inp.udzial)
        n = conn.execute("SELECT count(*) AS n FROM app.rozdzielnik WHERE projekt_id = %s",
                         (projekt["id"],)).fetchone()["n"]
        numer = rozdzielnik_numer(projekt["kod"], n + 1)
        rid = conn.execute(
            "INSERT INTO app.rozdzielnik (projekt_id, numer, status, obliczyl, obliczono, cena_netto, cena_brutto, "
            "suma, cel, roznica_fundusz) VALUES (%s, %s, 'szkic', %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (projekt["id"], numer, aktor, events.demo_now(conn), inp.koszt_netto, inp.koszt_brutto, wynik.suma,
             wynik.cel, wynik.roznica_fundusz)).fetchone()["id"]
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO app.rozdzielnik_pozycja (rozdzielnik_id, lokal_id, m2, kwota_dokladna, kwota) "
                            "VALUES (%s, %s, %s, %s, %s)",
                            [(rid, x.lokal_id, x.m2, x.kwota_dokladna, x.kwota) for x in wynik.rows])
        events.log_event(conn, projekt["id"], "rozdzielnik_obliczony", aktor, krok=kid, dane={
            "rozdzielnik_id": rid, "numer": numer, "udzial_proc": str(inp.udzial),
            "koszt_brutto": str(inp.koszt_brutto),
            "suma": str(wynik.suma), "cel": str(wynik.cel), "roznica_fundusz": str(wynik.roznica_fundusz),
            "faktury": [f["numer"] for f in inp.faktury], "lokale": len(wynik.rows)})
        projects._touch(conn, s, aktor)
    return numer, wynik


def _check_latest(r: Row | None, rozdzielnik_id: int | None) -> Row:
    if r is None:
        raise projects.ActionError("Najpierw oblicz rozdzielnik.")
    if rozdzielnik_id and r["id"] != rozdzielnik_id:
        raise projects.ActionError("Rozdzielnik został przeliczony. Sprawdź nową wersję.")
    return r


def approve_split(aktor: str, kid: int, rozdzielnik_id: int | None) -> str:
    """6.3, four eyes (6.6): raises money.FourEyesError when the approver computed it."""
    with db.tx(aktor, "Zatwierdź rozdzielnik") as conn:
        s = _lock(conn, kid)
        r = _check_latest(_latest_split(conn, s["projekt_id"], lock=True), rozdzielnik_id)
        if r["status"] != "szkic":
            raise projects.ActionError("Rozdzielnik jest już zatwierdzony.")
        money.check_four_eyes(r["obliczyl"], aktor)
        conn.execute("UPDATE app.rozdzielnik SET status = 'zatwierdzony', zatwierdzil = %s, zatwierdzono = %s "
                     "WHERE id = %s", (aktor, events.demo_now(conn), r["id"]))
        events.log_event(conn, s["projekt_id"], "rozdzielnik_zatwierdzony", aktor, krok=kid,
                         dane={"rozdzielnik_id": r["id"], "numer": r["numer"], "obliczyl": r["obliczyl"]})
        projects._touch(conn, s, aktor)
    return r["numer"]


def hand_over_split(aktor: str, kid: int, rozdzielnik_id: int | None) -> str:
    with db.tx(aktor, "Przekaż do księgowości") as conn:
        s = _lock(conn, kid)
        r = _check_latest(_latest_split(conn, s["projekt_id"], lock=True), rozdzielnik_id)
        if r["status"] == "szkic":
            raise projects.ActionError("Najpierw zatwierdź rozdzielnik.")
        if r["status"] == "wyslany":
            raise projects.ActionError("Rozdzielnik został już przekazany do księgowości.")
        conn.execute("UPDATE app.rozdzielnik SET status = 'wyslany' WHERE id = %s", (r["id"],))
        events.log_event(conn, s["projekt_id"], "rozdzielnik_wyslany", aktor, krok=kid,
                         dane={"rozdzielnik_id": r["id"], "numer": r["numer"]})
        projects._touch(conn, s, aktor)
    return r["numer"]


def set_owner_share(aktor: str, kid: int, text: str) -> Decimal:
    value = to_dec(text)
    if value is None or not 0 <= value <= 100:
        raise projects.ActionError("Udział właścicieli: wpisz liczbę od 0 do 100.")
    value = value.quantize(GROSZ, rounding=ROUND_HALF_UP)
    with db.tx(aktor, "Udział właścicieli") as conn:
        s = _lock(conn, kid)
        old = conn.execute("SELECT udzial_wlascicieli_proc AS u FROM app.projekt WHERE id = %s FOR UPDATE",
                           (s["projekt_id"],)).fetchone()["u"]
        conn.execute("UPDATE app.projekt SET udzial_wlascicieli_proc = %s WHERE id = %s", (value, s["projekt_id"]))
        events.log_event(conn, s["projekt_id"], "projekt_edytowany", aktor, krok=kid,
                         dane={"pole": "udzial_wlascicieli_proc", "przed": None if old is None else str(old),
                               "po": str(value)})
        projects._touch(conn, s, aktor)
    return value


@router.post("/panel/rozdzielnik/{kid}/oblicz")
def rozdzielnik_oblicz(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "rozdzielnik")
    try:
        numer, wynik = compute_split(user["login"], kid)
        flash(request, f"Obliczono rozdzielnik {numer}: {fmt(wynik.suma)} zł, różnica zaokrągleń "
                       f"{fmt(wynik.roznica_fundusz)} zł.")
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/rozdzielnik/{kid}/zatwierdz")
def rozdzielnik_zatwierdz(request: Request, user: CurrentUser, kid: int,
                          rozdzielnik_id: Annotated[int | None, Form()] = None) -> Response:
    s = _step(kid, "rozdzielnik")
    try:
        flash(request, f"Zatwierdzono rozdzielnik {approve_split(user['login'], kid, rozdzielnik_id)}.")
    except money.FourEyesError as e:
        flash(request, str(e))
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.get("/panel/rozdzielnik/{kid}/xlsx")
def rozdzielnik_xlsx(request: Request, user: CurrentUser, kid: int) -> Response:
    s = _step(kid, "rozdzielnik")
    with db.connection() as conn:
        projekt = _project(conn, s["projekt_id"])
        r = _latest_split(conn, s["projekt_id"])
        if r is None or r["status"] not in ("zatwierdzony", "wyslany"):
            flash(request, "Plik XLSX jest dostępny po zatwierdzeniu rozdzielnika.")
            return _back(s["projekt_id"], kid)
        wynik = _stored(conn, r, projekt["udzial_wlascicieli_proc"])
    names = projects.names_by_login()
    try:
        data = docs_out.rozdzielnik_xlsx(wynik, obliczyl=names.get(r["obliczyl"], r["obliczyl"]),
                                         zatwierdzil=names.get(r["zatwierdzil"], r["zatwierdzil"]),
                                         data=r["zatwierdzono"], numer=r["numer"])
    except (money.FourEyesError, money.MoneyError) as e:
        flash(request, str(e))
        return _back(s["projekt_id"], kid)
    filename = f"Rozdzielnik_{r['numer'].replace('/', '_')}.xlsx"
    return Response(data, media_type=XLSX_MIME, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/panel/rozdzielnik/{kid}/przekaz")
def rozdzielnik_przekaz(request: Request, user: CurrentUser, kid: int,
                        rozdzielnik_id: Annotated[int | None, Form()] = None) -> Response:
    s = _step(kid, "rozdzielnik")
    try:
        numer = hand_over_split(user["login"], kid, rozdzielnik_id)
        flash(request, f"Rozdzielnik {numer} przekazany do księgowości.")
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)


@router.post("/panel/rozdzielnik/{kid}/udzial")
def rozdzielnik_udzial(request: Request, user: CurrentUser, kid: int, udzial: Annotated[str, Form()] = "") -> Response:
    s = _step(kid, "rozdzielnik")
    try:
        flash(request, f"Udział właścicieli: {fmt_proc(set_owner_share(user['login'], kid, udzial))}%.")
    except ActionErrors as e:
        flash(request, str(e))
    return _back(s["projekt_id"], kid)
