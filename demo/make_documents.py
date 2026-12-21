"""Synthetic demo documents (APP_SPEC 12), all marked "Dane syntetyczne".

    python -m demo.make_documents

Writes into demo/dokumenty/:
- 3 contractor offers (PDF, kontrahenci 1-3) for the demo project, Lipowa 14 piony 3-5. Quantities
  come from the register; Fasadex (kontrahent 2) states pion 4 at +1.20 m² over the register.
- 2 inspector offers (PDF, kontrahenci 6-7): a lump sum, VAT 23 %.
- 2 KSeF-shaped invoices (XML) for the settlement project, Grabowa 27 piony 1-2: BetonTech
  (kontrahent 4, slab renovation, VAT 8 %) and Kontrola Budowlana (kontrahent 8, lump sum, VAT 23 %).
- manifest.json: every file with its sender, key figures and sha256, plus the contracts
  (app.umowa) the seed should create so the invoices match.
- The documents of the demo cases (docs/DEMO_CASES.md: board resolutions and emails, more offers,
  contracts signed in person or by email, notices, protocols, the owners' resolution and its vote
  cards), made by demo.case_documents and listed in the manifest under "sprawy".

The output is deterministic: same CRM, same bytes. documents_data() gives the same figures in Python.
"""

from __future__ import annotations

import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from fpdf import FPDF, FontFace, XPos, YPos

from app import config
from db.crm_data import BUDYNKI, KONTRAHENCI, WSPOLNOTY, build_crm

OUT_DIR = config.ROOT / "demo" / "dokumenty"
FONT_DIR = config.ROOT / "app" / "fonts"

DEMO_DAY = date(2027, 5, 17)   # = db.seed.DEMO_CLOCK: offers arrive on the demo day
PDF_CREATED = datetime(2027, 5, 17, 8, 0, tzinfo=timezone.utc)   # fixed, so the PDF bytes never change
GROSZ = Decimal("0.01")
SYNTH = "Dane syntetyczne"

# The demo project and the settlement project (APP_SPEC 12)
DEMO = {"budynek_id": 1, "piony": (3, 4, 5), "pietra": (1, 2, 3, 4, 5)}
SETTLEMENT = {"budynek_id": 5, "piony": (1, 2), "pietra": (1, 2, 3, 4, 5, 6, 7)}

SLAB = "Remont płyty balkonowej"
SLAB_SCOPE = ("Remont płyty balkonowej obejmuje: skucie warstw wykończeniowych, oczyszczenie i zabezpieczenie "
              "zbrojenia, reprofilację betonu, hydroizolację, nową posadzkę z płytek mrozoodpornych "
              "i okapnik.")
RAILING = "Wymiana balustrady stalowej ocynkowanej"
FLASHING = "Obróbki blacharskie krawędzi płyty"
FLASHING_MB_PER_BALCONY = Decimal("3.00")
SCAFFOLD = "Rusztowania i zabezpieczenie terenu"
WHOLE_UNITS = ("szt", "kpl", "usł.")   # shown without decimals in the PDF

# Contractor offers. Prices are net PLN; there is one clear cheapest per m² (Fasadex).
CONTRACTOR_OFFERS: tuple[dict[str, Any], ...] = (
    {"kontrahent_id": 1, "numer": "OF/2027/05/031", "cena_m2": "690.00", "balustrada": "1450.00",
     "obrobki": "95.00", "rusztowanie": None, "waznosc_dni": 30, "termin_tyg": 8, "gwarancja_lat": 5,
     "pion_delta": {},
     "uwagi": ["Rusztowania i zabezpieczenie terenu wliczone w ceny jednostkowe.",
               "Ilości przyjęto według zapytania ofertowego."],
     "temat": "Oferta – remont balkonów, Lipowa 14, piony 3–5"},
    {"kontrahent_id": 2, "numer": "12/05/2027", "cena_m2": "615.00", "balustrada": "1380.00",
     "obrobki": "88.00", "rusztowanie": "2400.00", "waznosc_dni": 45, "termin_tyg": 10, "gwarancja_lat": 3,
     "pion_delta": {4: Decimal("1.20")},
     "uwagi": ["Ilości płyt przyjęto według własnego obmiaru z natury.",
               "Rusztowania rozliczane osobno, ryczałtowo."],
     "temat": "Re: Zapytanie ofertowe – remont balkonów, Lipowa 14, piony 3–5"},
    {"kontrahent_id": 3, "numer": "PS/OF/118/2027", "cena_m2": "745.00", "balustrada": "1520.00",
     "obrobki": "110.00", "rusztowanie": None, "waznosc_dni": 30, "termin_tyg": 7, "gwarancja_lat": 7,
     "pion_delta": {},
     "uwagi": ["Cena obejmuje rusztowania, wywóz gruzu i sprzątanie po robotach.",
               "Możliwe rozpoczęcie robót od 1 lipca 2027 r."],
     "temat": "Oferta PS/OF/118/2027 – balkony Lipowa 14 (piony 3–5)"},
)

INSPECTOR_SCOPE = (
    "Pełnienie funkcji inspektora nadzoru inwestorskiego w specjalności konstrukcyjno-budowlanej przy remoncie "
    "płyt balkonowych w budynku przy ul. Lipowej 14 w Warszawie (piony 3–5, 15 balkonów): sprawdzenie oferty "
    "i harmonogramu wykonawcy, udział w przekazaniu placu budowy, kontrola jakości robót co najmniej raz "
    "w tygodniu oraz przy robotach zanikających (zbrojenie, hydroizolacja), potwierdzanie obmiarów, udział "
    "w odbiorach częściowych i końcowym oraz sprawdzenie faktur wykonawcy pod kątem zgodności z umową."
)
INSPECTOR_OFFERS: tuple[dict[str, Any], ...] = (
    {"kontrahent_id": 6, "numer": "IN/27/014", "ryczalt_netto": "6500.00", "waznosc_dni": 30,
     "data": date(2027, 5, 10),   # asked by phone, uploaded by hand on 10 May (docs/DEMO_CASES.md)
     "wizyty": "co najmniej 1 wizyta w tygodniu i na każde wezwanie wykonawcy"},
    {"kontrahent_id": 7, "numer": "NT/2027/09", "ryczalt_netto": "5800.00", "waznosc_dni": 60,
     "data": date(2027, 5, 10),
     "wizyty": "wizyty w uzgodnionym harmonogramie, nie rzadziej niż co 10 dni"},
)
VAT_OFFER_CONTRACTOR = Decimal("8")
VAT_INSPECTOR = Decimal("23")

# Invoices for the settlement project; their contracts are listed in documents_data()["contracts"].
INVOICE_SLAB = {"kontrahent_id": 4, "numer": "FV/2027/04/0187", "data": date(2027, 4, 30),
                "wykonanie": date(2027, 4, 28), "cena_m2": "650.00", "umowa_numer": "UM/GRA/2027/02",
                "umowa_data": date(2027, 2, 15)}
INVOICE_INSPECTOR = {"kontrahent_id": 8, "numer": "7/05/2027", "data": date(2027, 5, 4),
                     "wykonanie": date(2027, 4, 30), "ryczalt_netto": "4200.00", "umowa_numer": "UM/GRA/2027/03",
                     "umowa_data": date(2027, 2, 15)}
KSEF_NS = "http://crd.gov.pl/wzor/2025/06/25/13775/"   # FA(3); the parser ignores namespaces

MONTHS = ("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września",
          "października", "listopada", "grudnia")


# ---------------------------------------------------------------- helpers

def _money(x: Decimal) -> Decimal:
    return x.quantize(GROSZ, rounding=ROUND_HALF_UP)


def _pl_number(x: Decimal, places: int = 2) -> str:
    """Decimal('12345.6') -> '12 345,60'."""
    q = x.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    whole, _, frac = f"{abs(q):.{places}f}".partition(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return sign + " ".join(groups) + ("," + frac if frac else "")


def _count(n: int, one: str, few: str, many: str) -> str:
    """Polish plural: 1 rok, 3 lata, 5 lat; 22 tygodnie, 12 tygodni."""
    if n == 1:
        return f"{n} {one}"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} {few}"
    return f"{n} {many}"


def _locative(street: str) -> str:
    """'Lipowa' -> 'Lipowej' (przy ul. Lipowej); other forms stay as they are."""
    return street[:-1] + "ej" if street.endswith("a") else street


def _pl_date(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year} r."


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _kontrahent(crm: dict[str, list[tuple]], kid: int) -> dict[str, Any]:
    r = next(k for k in crm["kontrahent"] if k[0] == kid)
    return {"id": r[0], "typ": r[1], "nazwa": r[2], "nip": r[3], "ulica": r[4], "numer": r[5],
            "kod_pocztowy": r[6], "miasto": r[7], "osoba_kontaktowa": r[8], "email": r[9],
            "telefon": r[10], "rachunek": r[11], "uprawnienia": r[12], "tag": KONTRAHENCI[kid - 1][5]}


def _addressee(crm: dict[str, list[tuple]], budynek_id: int) -> dict[str, Any]:
    b = BUDYNKI[budynek_id - 1]
    w = WSPOLNOTY[b.wspolnota_id - 1]
    nip = next(r[4] for r in crm["wspolnota"] if r[0] == w.id)
    return {"wspolnota_id": w.id, "kod": w.kod, "nazwa": w.nazwa, "nip": nip, "budynek_id": b.id,
            "ulica": b.ulica, "numer": b.numer, "adres": f"ul. {b.ulica} {b.numer}, {w.kod_pocztowy} Warszawa"}


def _register(crm: dict[str, list[tuple]], spec: dict[str, Any]) -> dict[str, Any]:
    """Lokale with balconies in the given piony and floors, from crm.lokal."""
    klatki = {k[0] for k in crm["klatka"] if k[1] == spec["budynek_id"]}
    lokale = [
        {"lokal_id": r[0], "numer_lokalu": r[3], "pion": r[5], "pietro": r[4], "m2": r[10]}
        for r in crm["lokal"]
        if r[1] in klatki and r[5] in spec["piony"] and r[4] in spec["pietra"] and r[9] > 0
    ]
    lokale.sort(key=lambda lok: (lok["pion"], lok["pietro"]))
    m2 = {p: sum((lok["m2"] for lok in lokale if lok["pion"] == p), Decimal("0")) for p in spec["piony"]}
    balcony_count = {p: sum(1 for lok in lokale if lok["pion"] == p) for p in spec["piony"]}
    return {"budynek_id": spec["budynek_id"], "piony": list(spec["piony"]), "pietra": list(spec["pietra"]),
            "lokale": lokale, "m2_by_pion": m2, "balconies_by_pion": balcony_count,
            "m2_total": sum(m2.values(), Decimal("0"))}


def _line(opis: str, jm: str, ilosc: Decimal, cena: Decimal, pion: int | None) -> dict[str, Any]:
    return {"opis": opis, "jm": jm, "ilosc": ilosc, "cena_jedn_netto": cena,
            "wartosc_netto": _money(ilosc * cena), "pion": pion}


def _totals(lines: list[dict[str, Any]], rate: Decimal) -> dict[str, Decimal]:
    net = sum((ln["wartosc_netto"] for ln in lines), Decimal("0"))
    vat = _money(net * rate / 100)
    return {"net": net, "vat_rate": rate, "vat": vat, "gross": net + vat}


# ---------------------------------------------------------------- figures

def documents_data(plus_address: Callable[[str], str] = config.plus_address) -> dict[str, Any]:
    """Every figure of every demo document, as Decimals, without writing files."""
    crm = build_crm(plus_address)
    demo_reg, settle_reg = _register(crm, DEMO), _register(crm, SETTLEMENT)
    demo_to, settle_to = _addressee(crm, DEMO["budynek_id"]), _addressee(crm, SETTLEMENT["budynek_id"])
    docs: list[dict[str, Any]] = []

    for spec in CONTRACTOR_OFFERS:
        k = _kontrahent(crm, spec["kontrahent_id"])
        price = Decimal(spec["cena_m2"])
        m2 = {p: demo_reg["m2_by_pion"][p] + spec["pion_delta"].get(p, Decimal("0")) for p in DEMO["piony"]}
        lines: list[dict[str, Any]] = []
        for p in DEMO["piony"]:
            n = Decimal(demo_reg["balconies_by_pion"][p])
            lines.append(_line(SLAB, "m²", m2[p], price, p))
            lines.append(_line(RAILING, "szt", n, Decimal(spec["balustrada"]), p))
            lines.append(_line(FLASHING, "mb", n * FLASHING_MB_PER_BALCONY, Decimal(spec["obrobki"]), p))
        if spec["rusztowanie"]:
            lines.append(_line(SCAFFOLD, "kpl", Decimal("1"), Decimal(spec["rusztowanie"]), None))
        docs.append({
            "kind": "oferta_wykonawca", "file": f"oferta_{k['tag']}_lipowa14.pdf",
            "kontrahent_id": k["id"], "company": k["nazwa"], "nip": k["nip"], "sender_email": k["email"],
            "subject": spec["temat"], "number": spec["numer"], "date": DEMO_DAY, "budynek_id": DEMO["budynek_id"],
            "m2_by_pion": m2, "register_m2_by_pion": dict(demo_reg["m2_by_pion"]),
            "m2_differs_from_register": {p: m2[p] - demo_reg["m2_by_pion"][p]
                                         for p in DEMO["piony"] if m2[p] != demo_reg["m2_by_pion"][p]},
            "price_per_m2": price, "positions": lines, **_totals(lines, VAT_OFFER_CONTRACTOR),
            "validity_days": spec["waznosc_dni"], "completion_weeks": spec["termin_tyg"],
            "warranty_years": spec["gwarancja_lat"], "notes": list(spec["uwagi"]),
        })

    for spec in INSPECTOR_OFFERS:
        k = _kontrahent(crm, spec["kontrahent_id"])
        net = Decimal(spec["ryczalt_netto"])
        vat = _money(net * VAT_INSPECTOR / 100)
        docs.append({
            "kind": "oferta_inspektor", "file": f"oferta_{k['tag']}_lipowa14.pdf",
            "kontrahent_id": k["id"], "company": k["nazwa"], "nip": k["nip"], "sender_email": k["email"],
            "number": spec["numer"], "date": spec["data"], "budynek_id": DEMO["budynek_id"],
            "scope": INSPECTOR_SCOPE, "visits": spec["wizyty"], "licence": k["uprawnienia"],
            "net": net, "vat_rate": VAT_INSPECTOR, "vat": vat, "gross": net + vat,
            "validity_days": spec["waznosc_dni"],
        })

    contracts: list[dict[str, Any]] = []
    slab_k = _kontrahent(crm, INVOICE_SLAB["kontrahent_id"])
    slab_price = Decimal(INVOICE_SLAB["cena_m2"])
    slab_lines = [
        _line(f"{SLAB} – pion {p}, ul. Grabowa 27", "m²", settle_reg["m2_by_pion"][p], slab_price, p)
        for p in SETTLEMENT["piony"]
    ]
    insp_k = _kontrahent(crm, INVOICE_INSPECTOR["kontrahent_id"])
    insp_net = Decimal(INVOICE_INSPECTOR["ryczalt_netto"])
    insp_lines = [_line("Pełnienie funkcji inspektora nadzoru inwestorskiego – remont balkonów, "
                        "ul. Grabowa 27, piony 1–2", "usł.", Decimal("1"), insp_net, None)]
    for spec, k, lines, rate, tag in ((INVOICE_SLAB, slab_k, slab_lines, VAT_OFFER_CONTRACTOR, "wykonawca"),
                                      (INVOICE_INSPECTOR, insp_k, insp_lines, VAT_INSPECTOR, "inspektor")):
        totals = _totals(lines, rate)
        file = f"faktura_{k['tag']}_grabowa27.xml"
        docs.append({
            "kind": "faktura", "file": file, "kontrahent_id": k["id"], "company": k["nazwa"], "nip": k["nip"],
            "sender_email": k["email"], "number": spec["numer"], "date": spec["data"],
            "completion_date": spec["wykonanie"], "payment_due": spec["data"] + timedelta(days=14),
            "budynek_id": SETTLEMENT["budynek_id"], "buyer": settle_to["nazwa"], "buyer_nip": settle_to["nip"],
            "seller_account": k["rachunek"].replace(" ", ""), "positions": lines, **totals,
            "split_payment": tag == "wykonawca" and totals["gross"] > 15000,
            "price_per_m2": slab_price if tag == "wykonawca" else None,
            "shared_with_owners": tag == "wykonawca",
        })
        contracts.append({
            "kontrahent_id": k["id"], "nip": k["nip"], "numer": spec["umowa_numer"], "data": spec["umowa_data"],
            "wartosc_netto": totals["net"], "stawka_vat": rate, "brutto": totals["gross"],
            "nip_nabywcy": settle_to["nip"], "budynek_id": SETTLEMENT["budynek_id"], "for_invoice": file,
        })

    return {
        "demo_project": {**demo_reg, "addressee": demo_to},
        "settlement_project": {**settle_reg, "addressee": settle_to},
        "documents": docs,
        "contracts": contracts,
    }


# ---------------------------------------------------------------- PDF

class _Pdf(FPDF):
    def __init__(self, title: str, author: str) -> None:
        super().__init__(format="A4")
        self.add_font("DejaVu", "", str(FONT_DIR / "DejaVuSans.ttf"))
        self.add_font("DejaVu", "B", str(FONT_DIR / "DejaVuSans-Bold.ttf"))
        self.set_creation_date(PDF_CREATED)
        self.set_title(title)
        self.set_author(author)
        self.set_creator(f"Remonty POC – {SYNTH.lower()}")
        self.set_margins(18, 14, 18)
        self.set_auto_page_break(True, margin=20)
        self.add_page()

    def header(self) -> None:
        self.set_font("DejaVu", "B", 8)
        self.set_text_color(170, 40, 40)
        self.cell(0, 5, SYNTH.upper(), align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)
        self.set_font("DejaVu", "", 10)

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font("DejaVu", "", 7.5)
        self.set_text_color(110, 110, 110)
        self.cell(0, 5, f"{SYNTH} – dokument wygenerowany na potrzeby demonstracji. "
                        f"Strona {self.page_no()}/{{nb}}", align="C")
        self.set_text_color(0, 0, 0)

    def text_line(self, text: str, size: float = 10, bold: bool = False, align: str = "L", h: float = 5) -> None:
        self.set_font("DejaVu", "B" if bold else "", size)
        self.multi_cell(0, h, text, align=align, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def gap(self, h: float = 3) -> None:
        self.ln(h)

    def key_values(self, rows: list[tuple[str, str]], bold_last: bool = False) -> None:
        for i, (label, value) in enumerate(rows):
            bold = bold_last and i == len(rows) - 1
            self.set_font("DejaVu", "B" if bold else "", 10)
            self.set_x(self.l_margin + 84)
            self.cell(50, 6, label, align="L")
            self.cell(0, 6, value, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _letterhead(pdf: _Pdf, k: dict[str, Any], to: dict[str, Any], when: date) -> None:
    pdf.text_line(k["nazwa"], size=14, bold=True, h=7)
    pdf.text_line(f"ul. {k['ulica']} {k['numer']}, {k['kod_pocztowy']} {k['miasto']}", size=9, h=4.5)
    pdf.text_line(f"NIP {k['nip']} · tel. {k['telefon']}", size=9, h=4.5)
    if k.get("uprawnienia"):
        pdf.text_line(f"Uprawnienia budowlane nr {k['uprawnienia']}", size=9, h=4.5)
    pdf.gap(2)
    pdf.text_line(f"Warszawa, {_pl_date(when)}", align="R")
    pdf.gap(2)
    pdf.text_line("Zamawiający:", size=9, bold=True, h=4.5)
    pdf.text_line(to["nazwa"], size=10, h=5)
    pdf.text_line(to["adres"], size=10, h=5)
    pdf.text_line(f"NIP {to['nip']}", size=10, h=5)
    pdf.gap(5)


def _signature(pdf: _Pdf, k: dict[str, Any]) -> None:
    pdf.gap(8)
    pdf.text_line("Z poważaniem", align="R")
    pdf.gap(6)
    pdf.text_line(k["osoba_kontaktowa"], align="R")
    pdf.text_line(k["nazwa"], size=9, align="R")


def _contractor_pdf(doc: dict[str, Any], k: dict[str, Any], to: dict[str, Any]) -> bytes:
    pdf = _Pdf(f"Oferta {doc['number']}", k["nazwa"])
    _letterhead(pdf, k, to, doc["date"])
    pdf.text_line(f"OFERTA nr {doc['number']}", size=14, bold=True, align="C", h=7)
    pdf.gap(2)
    piony, pietra = doc.get("piony", DEMO["piony"]), doc.get("pietra", DEMO["pietra"])
    pdf.text_line(f"Dotyczy: remontu płyt balkonowych w budynku przy ul. {_locative(to['ulica'])} {to['numer']} "
                  f"w Warszawie, piony {piony[0]}–{piony[-1]} "
                  f"(lokale na piętrach {pietra[0]}–{pietra[-1]}).", size=10)
    pdf.gap(4)

    pdf.set_font("DejaVu", "", 8.5)
    heading = FontFace(emphasis="BOLD", fill_color=(232, 232, 232))
    with pdf.table(col_widths=(8, 70, 10, 10, 16, 24, 26), line_height=5.2, headings_style=heading,
                   text_align=("CENTER", "LEFT", "CENTER", "CENTER", "RIGHT", "RIGHT", "RIGHT")) as table:
        head = table.row()
        for label in ("Lp.", "Opis", "Pion", "j.m.", "Ilość", "Cena jedn. netto [zł]", "Wartość netto [zł]"):
            head.cell(label)
        for lp, ln in enumerate(doc["positions"], start=1):
            r = table.row()
            for value in (str(lp), ln["opis"], "–" if ln["pion"] is None else str(ln["pion"]), ln["jm"],
                          _pl_number(ln["ilosc"], 0 if ln["jm"] in WHOLE_UNITS else 2),
                          _pl_number(ln["cena_jedn_netto"]),
                          _pl_number(ln["wartosc_netto"])):
                r.cell(value)
    pdf.gap(3)
    pdf.key_values([
        ("Razem netto:", f"{_pl_number(doc['net'])} zł"),
        (f"VAT {_pl_number(doc['vat_rate'], 0)}%:", f"{_pl_number(doc['vat'])} zł"),
        ("Razem brutto:", f"{_pl_number(doc['gross'])} zł"),
    ], bold_last=True)
    pdf.gap(3)
    pdf.text_line(f"Cena remontu 1 m² płyty balkonowej: {_pl_number(doc['price_per_m2'])} zł netto.", bold=True)
    pdf.text_line(SLAB_SCOPE, size=9, h=4.5)
    pdf.gap(4)

    pdf.text_line("Warunki", size=11, bold=True, h=6)
    for item in (
        f"Termin realizacji: {_count(doc['completion_weeks'], 'tydzień', 'tygodnie', 'tygodni')} "
        "od przekazania placu budowy.",
        f"Gwarancja: {_count(doc['warranty_years'], 'rok', 'lata', 'lat')} na wykonane roboty.",
        f"Ważność oferty: {doc['validity_days']} dni od daty sporządzenia.",
        "Płatność: przelew 14 dni od odbioru końcowego, na podstawie faktury.",
    ):
        pdf.text_line(f"• {item}", size=9.5, h=5)
    pdf.gap(2)
    pdf.text_line("Uwagi", size=11, bold=True, h=6)
    for item in doc["notes"]:
        pdf.text_line(f"• {item}", size=9.5, h=5)
    _signature(pdf, k)
    return bytes(pdf.output())


def _inspector_pdf(doc: dict[str, Any], k: dict[str, Any], to: dict[str, Any]) -> bytes:
    pdf = _Pdf(f"Oferta {doc['number']}", k["nazwa"])
    _letterhead(pdf, k, to, doc["date"])
    pdf.text_line(f"OFERTA nr {doc['number']}", size=14, bold=True, align="C", h=7)
    pdf.text_line("na pełnienie funkcji inspektora nadzoru inwestorskiego", size=11, align="C", h=6)
    pdf.gap(4)
    pdf.text_line("Zakres", size=11, bold=True, h=6)
    pdf.text_line(doc["scope"], size=10, align="J")
    pdf.gap(2)
    pdf.text_line(f"Częstotliwość nadzoru: {doc['visits']}.", size=10)
    pdf.gap(4)
    pdf.text_line("Wynagrodzenie ryczałtowe", size=11, bold=True, h=6)
    pdf.key_values([
        ("Netto:", f"{_pl_number(doc['net'])} zł"),
        (f"VAT {_pl_number(doc['vat_rate'], 0)}%:", f"{_pl_number(doc['vat'])} zł"),
        ("Brutto:", f"{_pl_number(doc['gross'])} zł"),
    ], bold_last=True)
    pdf.gap(4)
    pdf.text_line("Warunki", size=11, bold=True, h=6)
    for item in (
        "Okres nadzoru: przez cały czas trwania robót, do odbioru końcowego.",
        f"Ważność oferty: {doc['validity_days']} dni od daty sporządzenia.",
        "Płatność: przelew 14 dni od odbioru końcowego, na podstawie faktury.",
    ):
        pdf.text_line(f"• {item}", size=9.5, h=5)
    _signature(pdf, k)
    return bytes(pdf.output())


# ---------------------------------------------------------------- KSeF XML

def _el(parent: ET.Element, tag: str, text: str | None = None, **attrs: str) -> ET.Element:
    e = ET.SubElement(parent, f"{{{KSEF_NS}}}{tag}", attrs)
    if text is not None:
        e.text = text
    return e


def _invoice_xml(doc: dict[str, Any], k: dict[str, Any], to: dict[str, Any]) -> bytes:
    ET.register_namespace("", KSEF_NS)
    root = ET.Element(f"{{{KSEF_NS}}}Faktura")
    nag = _el(root, "Naglowek")
    _el(nag, "KodFormularza", "FA", kodSystemowy="FA (3)", wersjaSchemy="1-0E")
    _el(nag, "WariantFormularza", "3")
    _el(nag, "DataWytworzeniaFa", f"{doc['date'].isoformat()}T10:00:00Z")
    _el(nag, "SystemInfo", f"Remonty POC – {SYNTH.lower()}")

    p1 = _el(root, "Podmiot1")
    d1 = _el(p1, "DaneIdentyfikacyjne")
    _el(d1, "NIP", k["nip"])
    _el(d1, "Nazwa", k["nazwa"])
    a1 = _el(p1, "Adres")
    _el(a1, "KodKraju", "PL")
    _el(a1, "AdresL1", f"ul. {k['ulica']} {k['numer']}")
    _el(a1, "AdresL2", f"{k['kod_pocztowy']} {k['miasto']}")

    p2 = _el(root, "Podmiot2")
    d2 = _el(p2, "DaneIdentyfikacyjne")
    _el(d2, "NIP", to["nip"])
    _el(d2, "Nazwa", to["nazwa"])
    a2 = _el(p2, "Adres")
    _el(a2, "KodKraju", "PL")
    street, _, city = to["adres"].partition(", ")
    _el(a2, "AdresL1", street)
    _el(a2, "AdresL2", city)
    _el(p2, "JST", "2")
    _el(p2, "GV", "2")

    fa = _el(root, "Fa")
    _el(fa, "KodWaluty", "PLN")
    _el(fa, "P_1", doc["date"].isoformat())
    _el(fa, "P_1M", "Warszawa")
    _el(fa, "P_2", doc["number"])
    _el(fa, "P_6", doc["completion_date"].isoformat())
    # FA rate buckets: P_13_1/P_14_1 = 23 %, P_13_2/P_14_2 = 8 %
    bucket = {Decimal("23"): "1", Decimal("8"): "2"}[doc["vat_rate"]]
    _el(fa, f"P_13_{bucket}", f"{doc['net']:.2f}")
    _el(fa, f"P_14_{bucket}", f"{doc['vat']:.2f}")
    _el(fa, "P_15", f"{doc['gross']:.2f}")
    adn = _el(fa, "Adnotacje")
    for tag, value in (("P_16", "2"), ("P_17", "2"), ("P_18", "2"),
                       ("P_18A", "1" if doc["split_payment"] else "2")):
        _el(adn, tag, value)
    _el(_el(adn, "Zwolnienie"), "P_19N", "1")
    _el(_el(adn, "NoweSrodkiTransportu"), "P_22N", "1")
    _el(adn, "P_23", "2")
    _el(_el(adn, "PMarzy"), "P_PMarzyN", "1")
    _el(fa, "RodzajFaktury", "VAT")
    for nr, ln in enumerate(doc["positions"], start=1):
        w = _el(fa, "FaWiersz")
        _el(w, "NrWierszaFa", str(nr))
        _el(w, "P_7", ln["opis"])
        _el(w, "P_8A", ln["jm"])
        _el(w, "P_8B", f"{ln['ilosc']:.2f}")
        _el(w, "P_9A", f"{ln['cena_jedn_netto']:.2f}")
        _el(w, "P_11", f"{ln['wartosc_netto']:.2f}")
        _el(w, "P_12", f"{doc['vat_rate']:.0f}")
    pay = _el(fa, "Platnosc")
    _el(_el(pay, "TerminPlatnosci"), "Termin", doc["payment_due"].isoformat())
    _el(pay, "FormaPlatnosci", "6")
    _el(_el(pay, "RachunekBankowy"), "NrRB", doc["seller_account"])

    stopka = _el(root, "Stopka")
    _el(_el(stopka, "Informacje"), "StopkaFaktury", f"{SYNTH} – faktura wygenerowana na potrzeby demonstracji.")
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True) + b"\n"


# ---------------------------------------------------------------- files

def make_documents(out_dir: Path = OUT_DIR,
                   plus_address: Callable[[str], str] = config.plus_address) -> dict[str, Any]:
    """Write every document and manifest.json into out_dir; return the manifest."""
    data = documents_data(plus_address)
    crm = build_crm(plus_address)
    out_dir.mkdir(parents=True, exist_ok=True)
    files: list[dict[str, Any]] = []
    for doc in data["documents"]:
        k = _kontrahent(crm, doc["kontrahent_id"])
        if doc["kind"] == "oferta_wykonawca":
            content = _contractor_pdf(doc, k, data["demo_project"]["addressee"])
        elif doc["kind"] == "oferta_inspektor":
            content = _inspector_pdf(doc, k, data["demo_project"]["addressee"])
        else:
            content = _invoice_xml(doc, k, data["settlement_project"]["addressee"])
        (out_dir / doc["file"]).write_bytes(content)
        files.append({**doc, "mime": "application/pdf" if doc["file"].endswith(".pdf") else "application/xml",
                      "size": len(content), "sha256": hashlib.sha256(content).hexdigest()})

    from demo.case_documents import case_documents   # imports this module, so not at the top

    case_files, case_extra = case_documents(plus_address, data["contracts"])
    sprawy: list[dict[str, Any]] = []
    for name, content, entry in case_files:
        (out_dir / name).write_bytes(content)
        sprawy.append({"plik": name, **entry, "mime": "application/pdf" if name.endswith(".pdf") else "application/xml",
                       "size": len(content), "sha256": hashlib.sha256(content).hexdigest()})

    manifest = _jsonable({
        "note": f"{SYNTH}. Wygenerowane przez python -m demo.make_documents.",
        "files": files,
        "demo_project": data["demo_project"],
        "settlement_project": data["settlement_project"],
        "contracts": data["contracts"],
        "sprawy": sprawy,       # documents of the demo cases, docs/DEMO_CASES.md
        **case_extra,
    })
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                           encoding="utf-8")
    return manifest


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    manifest = make_documents()
    for f in manifest["files"]:
        print(f"{f['file']:<40} {f['kind']:<17} brutto {f['gross']:>10} zł")
    for f in manifest["sprawy"]:
        print(f"{f['plik']:<48} {f['projekt']:<4} krok {f['krok']:<4} {f['tytul']}")
    print(f"Zapisano {len(manifest['files'])} plików, {len({f['plik'] for f in manifest['sprawy']})} dokumentów "
          f"spraw i manifest.json w {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
