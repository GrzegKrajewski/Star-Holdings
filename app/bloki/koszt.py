"""Money helpers shared by the blocks (APP_SPEC 6.6, 10): reading an offer, scope and cost from the
register, contracts and Annex no. 1, the stored rozdzielnik.

Code computes every amount with app.money (Decimal, half-up to the grosz). The pure helpers at the
top have no database and are unit tested; the readers below go through app.db.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg
from app import db, docs_out, drafts, events, money, projects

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


def lokale_rows(conn: Conn, pid: int) -> list[dict[str, Any]]:
    return conn.execute(LOKALE_SQL, (pid,)).fetchall()


def project_row(conn: Conn, pid: int) -> dict[str, Any]:
    p = conn.execute(projects.PROJECT_SQL + " AND p.id = %s", (pid,)).fetchone()
    if p is None:
        raise projects.ActionError("Nie ma takiego projektu.")
    return p


def piony_of(projekt: Row) -> list[int]:
    return sorted({int(x) for x in (projekt.get("zakres") or {}).get("wartosci") or []})


def chosen_offer(conn: Conn, pid: int, *, inspector: bool, tor: str | None = None) -> dict[str, Any] | None:
    """The offer marked wybrana on a contractor track (tor without 'Inspektor') or on the inspector track;
    the one on the step's own track first."""
    offers = [o for o in conn.execute(OFFERS_SQL, (pid,)).fetchall()
              if (is_inspector(o["tor"]) or o["typ_firmy"] == "inspektor nadzoru") == inspector]
    same = [o for o in offers if tor and (o["tor"] or "") == tor]
    return (same or offers or [None])[0]


def last_event(conn: Conn, kid: int, typ: str) -> dict[str, Any] | None:
    return conn.execute("SELECT aktor, czas, dane FROM app.zdarzenie WHERE krok = %s AND typ = %s "
                        "ORDER BY id DESC LIMIT 1", (str(kid), typ)).fetchone()


def who(names: Mapping[str, str], event: Row | None) -> dict[str, Any] | None:
    if event is None:
        return None
    return {"kto": names.get(event["aktor"], event["aktor"]), "czas": event["czas"], "dane": event["dane"] or {}}


def cost_view(k: money.CostResult) -> dict[str, Any]:
    return {
        "cena_m2": fmt(k.cena_m2_netto), "stawka": fmt_proc(k.stawka_vat), "m2": fmt(k.m2_razem),
        "piony": [{"pion": p.pion, "lokale": p.liczba_lokali, "m2": fmt(p.m2), "netto": fmt(p.netto)} for p in k.piony],
        "pozycje": [{"opis": p.opis, "jm": p.jm, "ilosc": fmt(p.ilosc), "cena": fmt(p.cena_jedn_netto),
                     "netto": fmt(p.netto)} for p in k.pozycje],
        "netto_plyty": fmt(k.netto_plyty), "netto": fmt(k.netto), "vat": fmt(k.vat), "brutto": fmt(k.brutto),
    }


def comparison(scope: Scope, lokale: Sequence[Row]) -> list[dict[str, Any]]:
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


# ============================================================================== contracts


@dataclass
class Contract:
    inspektor: bool
    numer: str
    oferta: dict[str, Any] | None
    koszt: money.CostResult | None
    blad: str | None
    umowa: dict[str, Any] | None  # the app.umowa row, once created


def contract(conn: Conn, projekt: Row, krok: Row) -> Contract:
    """The contract of the step's track. A contract already recorded with the chosen company keeps its
    own number and date (e.g. UM/GRA/2027/02); otherwise the number is made from the project code."""
    inspektor = is_inspector(krok.get("tor"))
    tor = krok.get("tor") or ("Inspektor" if inspektor else "Wykonawca")
    numer = umowa_numer(projekt["kod"], tor)
    oferta = chosen_offer(conn, projekt["id"], inspector=inspektor, tor=krok.get("tor"))
    umowa = None
    if oferta is not None:
        umowa = conn.execute("SELECT * FROM app.umowa WHERE projekt_id = %s AND kontrahent_id = %s ORDER BY id LIMIT 1",
                             (projekt["id"], oferta["kontrahent_id"])).fetchone()
    if umowa is None:
        umowa = conn.execute("SELECT * FROM app.umowa WHERE projekt_id = %s AND numer = %s ORDER BY id LIMIT 1",
                             (projekt["id"], numer)).fetchone()
    numer = umowa["numer"] if umowa else numer
    if oferta is None:
        return Contract(inspektor, numer, None, None,
                        f"Brak wybranej oferty {'inspektora' if inspektor else 'wykonawcy'}.", umowa)
    if inspektor:
        koszt = lump_sum_cost(oferta["dane"] or {})
        blad = None if koszt else "Oferta inspektora nie ma kwoty netto."
        return Contract(inspektor, numer, oferta, koszt, blad, umowa)
    scope = compute_scope(lokale_rows(conn, projekt["id"]), oferta["dane"] or {}, no_offer="")
    return Contract(inspektor, numer, oferta, scope.koszt, scope.blad, umowa)


def ensure_umowa(conn: Conn, aktor: str, s: Row, c: Contract) -> dict[str, Any]:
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


def annex(conn: Conn, projekt: Row, c: Contract) -> bytes:
    assert c.koszt is not None and c.oferta is not None
    when = (c.umowa or {}).get("data") or events.demo_today(conn)
    return docs_out.zalacznik_nr1_pdf(c.koszt, projekt=projekt["nazwa"], wspolnota=projekt["wspolnota"],
                                      wykonawca=c.oferta["firma"], data=when, umowa_nr=c.numer)


def offer_dates(c: Contract, projekt: Row) -> dict[str, str]:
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
    k, d = c.koszt, offer_dates(c, projekt)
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
                    "piony": piony_of(projekt)},
        "wykonawca": {"nazwa": c.oferta["firma"], "nip": c.oferta["nip"]},
        "warunki": {"wartosc_netto": text_pl(k.netto), "stawka_vat": f"{fmt_proc(k.stawka_vat)}%",
                    "wartosc_brutto": text_pl(k.brutto), "termin_realizacji": d["termin"],
                    "gwarancja_lat": d["gwarancja"], "inne": inne},
        "zalaczniki": [] if c.inspektor else ["Załącznik nr 1 – zestawienie lokali i m²"],
        "termin_odpowiedzi": "",
    }


def annex_attachment(kid: int) -> list[drafts.Attachment]:
    with db.connection() as conn:
        s = conn.execute("SELECT id, projekt_id, tor FROM app.krok_projektu WHERE id = %s", (kid,)).fetchone()
        projekt = project_row(conn, s["projekt_id"])
        c = contract(conn, projekt, s)
        if c.inspektor:
            return []
        if c.koszt is None:
            raise projects.ActionError(c.blad or "Brak danych do Załącznika nr 1.")
        return [(PDF_NAME, PDF_MIME, annex(conn, projekt, c))]
