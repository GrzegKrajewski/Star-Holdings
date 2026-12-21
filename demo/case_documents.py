"""Documents for the demo cases of docs/DEMO_CASES.md, all marked "Dane syntetyczne".

Called by demo.make_documents (python -m demo.make_documents); listed in manifest.json under
"sprawy", apart from "files" (the offers and invoices of APP_SPEC 12, which other code reads).

Each entry says which case (projekt) and step (krok) the file belongs to, who added it and when,
and for signed documents how they were signed: "osobiscie" (a scan, with date and place) or
"email" (the party's signed copy that came back to the inbox). The figures come from the
synthetic register (db.crm_data), so offers, contracts, protocols and the invoice agree.
The output is deterministic: same CRM, same bytes.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fpdf import FontFace, XPos, YPos

from db.crm_data import build_crm
from demo.make_documents import (
    DEMO, FLASHING, FLASHING_MB_PER_BALCONY, RAILING, SCAFFOLD, SETTLEMENT, SLAB, SLAB_SCOPE,
    VAT_INSPECTOR, VAT_OFFER_CONTRACTOR, _addressee, _contractor_pdf, _inspector_pdf,
    _invoice_xml, _kontrahent, _line, _locative, _money, _Pdf, _pl_date, _pl_number, _register, _totals,
)

ADMINS = {"bolek": ("Bolek Mazur", "+48 501 100 201"), "lolek": ("Lolek Kowal", "+48 501 100 202")}
INK = (28, 48, 140)
STAMP = (170, 35, 60)

# The projects of docs/DEMO_CASES.md that carry documents. spec = building, piony, floors with balconies.
CASES: dict[str, dict[str, Any]] = {
    "L14": {"spec": DEMO, "tag": "lipowa14"},
    "G27": {"spec": SETTLEMENT, "tag": "grabowa27"},
    "J8": {"spec": {"budynek_id": 7, "piony": (1, 2, 3, 4, 5), "pietra": (1, 2, 3)}, "tag": "jasminowa8"},
    "S3": {"spec": {"budynek_id": 3, "piony": (1, 2, 3), "pietra": (1, 2, 3, 4)}, "tag": "sasanki3"},
    "S5": {"spec": {"budynek_id": 4, "piony": (1, 2, 3, 4, 5, 6), "pietra": (1, 2, 3, 4)}, "tag": "sasanki5"},
}

# Uchwały zarządu approving each renovation (step 1.1).
RESOLUTIONS = (
    {"case": "L14", "nr": "4/2027", "data": date(2027, 5, 6), "plan": "2/2027", "budzet": "85000.00",
     "termin": "lipiec–sierpień 2027 r.", "inspektor": True, "dodano": datetime(2027, 5, 10, 9, 40)},
    {"case": "G27", "nr": "11/2026", "data": date(2026, 11, 12), "plan": "7/2026", "budzet": "70000.00",
     "termin": "marzec–kwiecień 2027 r.", "inspektor": True, "dodano": datetime(2026, 11, 19, 9, 15)},
    {"case": "J8", "nr": "2/2027", "data": date(2027, 1, 26), "plan": "1/2027", "budzet": "60000.00",
     "termin": "czerwiec–lipiec 2027 r.", "inspektor": False, "dodano": datetime(2027, 2, 3, 10, 5)},
    {"case": "S3", "nr": "3/2026", "data": date(2026, 4, 8), "plan": "1/2026", "budzet": "75000.00",
     "termin": "wrzesień–październik 2026 r.", "inspektor": False, "dodano": datetime(2026, 4, 15, 11, 20)},
)

# Contractor offers received in step 1.2 (G27 asks for slabs only, so no railings or flashing).
CASE_OFFERS = (
    {"case": "G27", "kontrahent_id": 4, "numer": "OF/BT/2026/211", "data": date(2026, 11, 30), "cena_m2": "650.00",
     "balustrada": None, "obrobki": None, "rusztowanie": None, "waznosc_dni": 60, "termin_tyg": 6, "gwarancja_lat": 5,
     "uwagi": ["Wycena obejmuje wyłącznie płyty balkonowe, zgodnie z zapytaniem.",
               "Rusztowanie wysuwne z dachu wliczone w cenę."]},
    {"case": "G27", "kontrahent_id": 5, "numer": "R/2026/11/58", "data": date(2026, 12, 1), "cena_m2": "720.00",
     "balustrada": None, "obrobki": None, "rusztowanie": "3200.00", "waznosc_dni": 30, "termin_tyg": 8,
     "gwarancja_lat": 5, "uwagi": ["Rusztowania rozliczane ryczałtowo.", "Start robót możliwy od marca 2027 r."]},
    {"case": "G27", "kontrahent_id": 1, "numer": "OF/2026/12/004", "data": date(2026, 12, 2), "cena_m2": "690.00",
     "balustrada": None, "obrobki": None, "rusztowanie": None, "waznosc_dni": 30, "termin_tyg": 7, "gwarancja_lat": 5,
     "uwagi": ["Rusztowania i zabezpieczenie terenu wliczone w ceny jednostkowe."]},
    {"case": "J8", "kontrahent_id": 2, "numer": "07/02/2027", "data": date(2027, 2, 15), "cena_m2": "640.00",
     "balustrada": "1390.00", "obrobki": "90.00", "rusztowanie": None, "waznosc_dni": 45, "termin_tyg": 6,
     "gwarancja_lat": 5, "uwagi": ["Roboty z podnośnika koszowego, bez rusztowań.",
                                   "Ilości przyjęto według zapytania ofertowego."]},
    {"case": "J8", "kontrahent_id": 3, "numer": "PS/OF/021/2027", "data": date(2027, 2, 17), "cena_m2": "760.00",
     "balustrada": "1540.00", "obrobki": "105.00", "rusztowanie": None, "waznosc_dni": 30, "termin_tyg": 5,
     "gwarancja_lat": 7, "uwagi": ["Cena obejmuje wywóz gruzu i sprzątanie po robotach."]},
    {"case": "S3", "kontrahent_id": 5, "numer": "R/2026/05/17", "data": date(2026, 5, 4), "cena_m2": "670.00",
     "balustrada": "1420.00", "obrobki": "92.00", "rusztowanie": None, "waznosc_dni": 30, "termin_tyg": 7,
     "gwarancja_lat": 5, "uwagi": ["Rusztowania wliczone w ceny jednostkowe.",
                                   "Ilości przyjęto według zapytania ofertowego."]},
    {"case": "S3", "kontrahent_id": 1, "numer": "OF/2026/05/009", "data": date(2026, 5, 6), "cena_m2": "700.00",
     "balustrada": "1460.00", "obrobki": "96.00", "rusztowanie": None, "waznosc_dni": 30, "termin_tyg": 8,
     "gwarancja_lat": 5, "uwagi": ["Termin realizacji liczony od przekazania placu budowy."]},
)
G27_INSPECTOR_OFFERS = (
    {"kontrahent_id": 8, "numer": "KB/26/77", "data": date(2026, 11, 27), "ryczalt_netto": "4200.00",
     "waznosc_dni": 60, "wizyty": "wizyta co tydzień oraz przy każdym odbiorze zbrojenia i hydroizolacji"},
    {"kontrahent_id": 6, "numer": "IN/26/131", "data": date(2026, 11, 30), "ryczalt_netto": "4800.00",
     "waznosc_dni": 30, "wizyty": "co najmniej 1 wizyta w tygodniu i na każde wezwanie wykonawcy"},
)

# Contracts of the cases. G27's two match the invoices of make_documents (same numbers and values).
CHOSEN = {"G27": 4, "J8": 2, "S3": 5}
CONTRACTS = (
    {"case": "G27", "numer": "UM/GRA/2027/02", "kontrahent_id": 4, "data": date(2027, 2, 15), "rola": "wykonawca",
     "podpis": "osobiscie", "miejsce": "świetlica wspólnoty, ul. Grabowa 27, Warszawa",
     "termin": ("15 marca 2027 r.", "30 kwietnia 2027 r."), "projekt_dodano": datetime(2027, 1, 29, 14, 0)},
    {"case": "G27", "numer": "UM/GRA/2027/03", "kontrahent_id": 8, "data": date(2027, 2, 15), "rola": "inspektor",
     "podpis": "osobiscie", "miejsce": "świetlica wspólnoty, ul. Grabowa 27, Warszawa",
     "termin": ("15 marca 2027 r.", "30 kwietnia 2027 r."), "projekt_dodano": datetime(2027, 1, 29, 14, 20)},
    {"case": "J8", "numer": "UM/JAS/2027/03", "kontrahent_id": 2, "data": date(2027, 4, 14), "rola": "wykonawca",
     "podpis": "email", "zwrot": {"wykonawca": datetime(2027, 4, 16, 11, 42), "zarzad": datetime(2027, 4, 28, 19, 5)},
     "termin": ("7 czerwca 2027 r.", "16 lipca 2027 r."), "projekt_dodano": datetime(2027, 3, 17, 13, 30)},
    {"case": "S3", "numer": "UM/SAS/2026/04", "kontrahent_id": 5, "data": date(2026, 7, 6), "rola": "wykonawca",
     "podpis": "email", "zwrot": {"wykonawca": datetime(2026, 7, 8, 9, 14), "zarzad": datetime(2026, 7, 13, 20, 31)},
     "termin": ("1 września 2026 r.", "16 października 2026 r."), "projekt_dodano": datetime(2026, 6, 16, 12, 0)},
)

# Stairwell notices (step 4.1) and protocols (4.5 otwarcie, 5.2 odbiór), signed in person.
NOTICES = (
    {"case": "G27", "data": date(2027, 2, 22), "start": date(2027, 3, 15), "koniec": date(2027, 4, 30),
     "kolejnosc": "najpierw pion 1, potem pion 2", "dodano": datetime(2027, 2, 22, 12, 10)},
    {"case": "S3", "data": date(2026, 8, 10), "start": date(2026, 9, 1), "koniec": date(2026, 10, 16),
     "kolejnosc": "kolejno piony 1, 2 i 3", "dodano": datetime(2026, 8, 10, 10, 30)},
)
PROTOCOLS = (
    {"case": "G27", "rodzaj": "otwarcie", "data": date(2027, 3, 15), "miejsce": "plac budowy, ul. Grabowa 27, Warszawa",
     "krok": "4.5", "dodano": datetime(2027, 3, 15, 13, 0)},
    {"case": "G27", "rodzaj": "odbior", "data": date(2027, 4, 29), "miejsce": "ul. Grabowa 27, Warszawa",
     "krok": "5.2", "dodano": datetime(2027, 4, 29, 15, 0),
     "rozne": {(2, 3): (Decimal("-0.40"), "Ubytek płyty przy ścianie – część powierzchni bez nowej posadzki.")}},
    {"case": "S3", "rodzaj": "otwarcie", "data": date(2026, 9, 1), "miejsce": "plac budowy, ul. Sasanki 3, Warszawa",
     "krok": "4.5", "dodano": datetime(2026, 9, 1, 12, 30)},
    {"case": "S3", "rodzaj": "odbior", "data": date(2026, 10, 20), "miejsce": "ul. Sasanki 3, Warszawa",
     "krok": "5.2", "dodano": datetime(2026, 10, 20, 14, 45), "rozne": {}},
)
S3_INVOICE = {"numer": "FV/R/2026/10/112", "data": date(2026, 10, 23), "wykonanie": date(2026, 10, 20)}

# The owners' resolution (template uchwala) of WM Jaśminowa 8: every lokal votes, weighted by udział.
UCHWALA = {"nr": "3/2027", "tytul": "zmiany wysokości zaliczki na fundusz remontowy",
           "z": "2,00", "na": "2,80", "od": date(2027, 7, 1), "termin": date(2027, 5, 21),
           "zawiadomienie": date(2027, 5, 5), "glosy_do": date(2027, 5, 16)}
VOTE_SEED = 2032   # 39 of 64 lokale voted by 16 May; "za" holds 49.24 % of udziały: one vote short
VOTE_FIXED = {3: "za", 40: "za", 42: "za", 21: "za", 50: "przeciw", 54: "za", 60: None}
PAPER_CARDS = (21, 50, 54)   # owners without email who voted on paper; their cards are scanned
VOTE_DAY_FIXED = {50: date(2027, 5, 13)}   # lok. 50's card was handed in before the scan of 14 May


# ---------------------------------------------------------------- drawing helpers

class _CasePdf(_Pdf):
    """_Pdf with an optional scan look (warm paper, a 'skan' note) and a PROJEKT watermark."""

    def __init__(self, title: str, author: str, scan: bool = False, draft: bool = False) -> None:
        self.scan, self.draft = scan, draft
        super().__init__(title, author)

    def text_line(self, text: str, size: float = 10, bold: bool = False, align: str = "L", h: float = 5) -> None:
        super().text_line(text.replace("r..", "r.").replace("r.,.", "r.,"), size, bold, align, h)

    def header(self) -> None:
        if self.scan:
            self.set_fill_color(246, 244, 238)
            self.rect(0, 0, self.w, self.h, style="F")
        if self.draft:
            self.set_font("DejaVu", "B", 70)
            self.set_text_color(236, 236, 236)
            with self.rotation(35, self.w / 2, self.h / 2):
                self.text(self.w / 2 - 62, self.h / 2 + 10, "PROJEKT")
        super().header()
        if self.scan:
            self.set_y(9)
            self.set_font("DejaVu", "", 7)
            self.set_text_color(120, 120, 120)
            self.cell(0, 4, "Skan dokumentu podpisanego", align="L")
            self.set_text_color(0, 0, 0)
            self.set_y(19)
            self.set_font("DejaVu", "", 10)


def _ink(pdf: _CasePdf, x: float, y: float, name: str, w: float = 36) -> None:
    """A handwritten-looking signature, different for every name: initial loops, a slanted wave, a flourish."""
    rnd = random.Random(name)
    pdf.set_draw_color(*INK)
    pdf.set_line_width(rnd.uniform(0.35, 0.5))
    initials = [p[0] for p in name.split()[:2]]
    cx = x + 2
    for _ in initials:                       # one tall loop per initial
        r, h, tilt = rnd.uniform(0.9, 1.9), rnd.uniform(4.5, 7.5), rnd.uniform(-0.6, 0.6)
        loop = [(cx + r * math.cos(t / 8) + tilt * math.sin(t / 8) * 2, y - h / 2 + h / 2 * math.sin(t / 8))
                for t in range(0, 56)]
        pdf.polyline(loop)
        cx += r * 2 + rnd.uniform(0.5, 2)
    freq, phase = rnd.uniform(8, 20), rnd.uniform(0, 3)
    amp, slant, length = rnd.uniform(1.0, 2.6), rnd.uniform(-2.5, 1.5), w * rnd.uniform(0.7, 1.0)
    pts = []
    for i in range(70):
        t = i / 69
        pts.append((cx + t * (length - (cx - x)), y + slant * t
                    - math.sin(t * freq + phase) * amp * (1 - 0.6 * t) - abs(math.sin(t * freq / 2)) * 0.8))
    pdf.polyline(pts)
    if rnd.random() < 0.7:                   # underline flourish
        y2 = y + rnd.uniform(1.5, 3.0)
        pdf.line(x + rnd.uniform(0, 6), y2, x + length * rnd.uniform(0.8, 1.1), y2 - rnd.uniform(-1, 2))
    pdf.set_draw_color(0, 0, 0)
    pdf.set_line_width(0.2)


def _stamp(pdf: _CasePdf, x: float, y: float, lines: list[str], angle: float = 4) -> None:
    pdf.set_draw_color(*STAMP)
    pdf.set_text_color(*STAMP)
    pdf.set_line_width(0.5)
    width = 62
    with pdf.rotation(angle, x + width / 2, y + 7):
        pdf.rect(x, y, width, 5 + 4 * len(lines))
        pdf.set_font("DejaVu", "B", 7)
        for i, ln in enumerate(lines):
            pdf.set_xy(x, y + 2 + 4 * i)
            pdf.cell(width, 4, ln, align="C")
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    pdf.set_line_width(0.2)


def _sign_block(pdf: _CasePdf, left_title: str, left: list[str], right_title: str, right: list[str],
                sign_left: bool, sign_right: bool, stamp_left: list[str] | None = None) -> None:
    """Two signature columns; names are printed under the lines, ink only where the party signed."""
    pdf.gap(8)
    if pdf.get_y() > pdf.h - 70:
        pdf.add_page()
    y0 = pdf.get_y()
    col = (pdf.w - pdf.l_margin - pdf.r_margin) / 2
    for c, (title, names, signed) in enumerate(((left_title, left, sign_left), (right_title, right, sign_right))):
        x = pdf.l_margin + c * col
        pdf.set_xy(x, y0)
        pdf.set_font("DejaVu", "B", 10)
        pdf.cell(col - 6, 5, title, align="C")
        for i, name in enumerate(names):
            ly = y0 + 20 + i * 18
            if signed:
                _ink(pdf, x + 14, ly - 3, name)
            pdf.set_draw_color(120, 120, 120)
            pdf.line(x + 8, ly, x + col - 14, ly)
            pdf.set_xy(x, ly + 0.5)
            pdf.set_font("DejaVu", "", 8)
            pdf.cell(col - 6, 4, name, align="C")
    if stamp_left and sign_left:
        _stamp(pdf, pdf.l_margin + 4, y0 + 22 + 18 * len(left), stamp_left)
    pdf.set_draw_color(0, 0, 0)
    pdf.set_y(y0 + 24 + 18 * max(len(left), len(right)) + (14 if stamp_left and sign_left else 0))
    pdf.set_font("DejaVu", "", 10)


def _amt(x: Decimal, places: int = 2) -> str:
    """An amount for running text: thousands kept together with no-break spaces."""
    return _pl_number(x, places).replace(" ", "\u00a0")


def _out(pdf: _CasePdf) -> bytes:
    return bytes(pdf.output())


# ---------------------------------------------------------------- register lookups

class _Crm:
    def __init__(self, plus_address: Callable[[str], str]) -> None:
        self.plus = plus_address
        self.crm = build_crm(plus_address)
        self.owner = {r[0]: r for r in self.crm["wlasciciel"]}

    def zarzad(self, wspolnota_id: int) -> list[dict[str, str]]:
        out = []
        for z in self.crm["zarzad_czlonek"]:
            if z[1] == wspolnota_id:
                o = self.owner[z[2]]
                out.append({"imie_nazwisko": f"{o[1]} {o[2]}", "funkcja": z[3], "email": o[3], "telefon": o[4]})
        return out

    def lokale(self, budynek_id: int) -> list[dict[str, Any]]:
        klatki = {k[0] for k in self.crm["klatka"] if k[1] == budynek_id}
        rows = []
        for r in self.crm["lokal"]:
            if r[1] in klatki:
                o = self.owner[r[2]]
                rows.append({"numer": r[3], "pietro": r[4], "pion": r[5], "m2_lokalu": r[7], "udzial": r[8],
                             "m2": r[10], "wlasciciel": f"{o[1]} {o[2]}", "email": o[3]})
        return sorted(rows, key=lambda x: x["numer"])

    def admin_email(self, login: str) -> str:
        return self.plus(login)


def _case_to(c: _Crm, case: str) -> dict[str, Any]:
    return _addressee(c.crm, CASES[case]["spec"]["budynek_id"])


def _piony(spec: dict[str, Any]) -> str:
    p = spec["piony"]
    return f"{p[0]}–{p[-1]}" if len(p) > 1 else str(p[0])


def _where(to: dict[str, Any]) -> str:
    return f"ul. {_locative(to['ulica'])} {to['numer']} w Warszawie"


# ---------------------------------------------------------------- figures

def _offer(c: _Crm, spec: dict[str, Any]) -> dict[str, Any]:
    case = CASES[spec["case"]]
    reg = _register(c.crm, case["spec"])
    k = _kontrahent(c.crm, spec["kontrahent_id"])
    price = Decimal(spec["cena_m2"])
    lines: list[dict[str, Any]] = []
    for p in case["spec"]["piony"]:
        n = Decimal(reg["balconies_by_pion"][p])
        lines.append(_line(SLAB, "m²", reg["m2_by_pion"][p], price, p))
        if spec["balustrada"]:
            lines.append(_line(RAILING, "szt", n, Decimal(spec["balustrada"]), p))
        if spec["obrobki"]:
            lines.append(_line(FLASHING, "mb", n * FLASHING_MB_PER_BALCONY, Decimal(spec["obrobki"]), p))
    if spec["rusztowanie"]:
        lines.append(_line(SCAFFOLD, "kpl", Decimal("1"), Decimal(spec["rusztowanie"]), None))
    return {"kind": "oferta_wykonawca", "file": f"oferta_{k['tag']}_{case['tag']}.pdf", "case": spec["case"],
            "kontrahent_id": k["id"], "company": k["nazwa"], "nip": k["nip"], "sender_email": k["email"],
            "number": spec["numer"], "date": spec["data"], "piony": case["spec"]["piony"],
            "pietra": case["spec"]["pietra"], "price_per_m2": price, "positions": lines,
            **_totals(lines, VAT_OFFER_CONTRACTOR), "validity_days": spec["waznosc_dni"],
            "completion_weeks": spec["termin_tyg"], "warranty_years": spec["gwarancja_lat"],
            "notes": list(spec["uwagi"]), "railing": spec["balustrada"], "flashing": spec["obrobki"]}


def _inspector_offer(c: _Crm, spec: dict[str, Any]) -> dict[str, Any]:
    k = _kontrahent(c.crm, spec["kontrahent_id"])
    net = Decimal(spec["ryczalt_netto"])
    vat = _money(net * VAT_INSPECTOR / 100)
    scope = ("Pełnienie funkcji inspektora nadzoru inwestorskiego w specjalności konstrukcyjno-budowlanej przy "
             "remoncie płyt balkonowych w budynku przy ul. Grabowej 27 w Warszawie (piony 1–2, 14 balkonów): "
             "sprawdzenie harmonogramu wykonawcy, udział w przekazaniu placu budowy, kontrola robót zanikających "
             "(zbrojenie, hydroizolacja), potwierdzanie obmiarów, udział w odbiorze końcowym oraz sprawdzenie "
             "faktury wykonawcy pod kątem zgodności z umową.")
    return {"kind": "oferta_inspektor", "file": f"oferta_{k['tag']}_grabowa27.pdf", "case": "G27",
            "kontrahent_id": k["id"], "company": k["nazwa"], "nip": k["nip"], "sender_email": k["email"],
            "number": spec["numer"], "date": spec["data"], "scope": scope, "visits": spec["wizyty"],
            "licence": k["uprawnienia"], "net": net, "vat_rate": VAT_INSPECTOR, "vat": vat, "gross": net + vat,
            "validity_days": spec["waznosc_dni"]}


def _contract_figures(c: _Crm, spec: dict[str, Any], offers: dict[tuple[str, int], dict[str, Any]],
                      settlement_contracts: list[dict[str, Any]]) -> dict[str, Any]:
    """Contract value: G27 from make_documents' contracts (they match the invoices), others from the offer."""
    case = CASES[spec["case"]]
    reg = _register(c.crm, case["spec"])
    k = _kontrahent(c.crm, spec["kontrahent_id"])
    if spec["case"] == "G27":
        base = next(x for x in settlement_contracts if x["numer"] == spec["numer"])
        net, rate = base["wartosc_netto"], base["stawka_vat"]
        price = Decimal("650.00") if spec["rola"] == "wykonawca" else None
        railing = flashing = None
    else:
        offer = offers[(spec["case"], spec["kontrahent_id"])]
        net, rate, price = offer["net"], offer["vat_rate"], offer["price_per_m2"]
        railing, flashing = offer["railing"], offer["flashing"]
    vat = _money(net * rate / 100)
    annex = []
    if spec["rola"] == "wykonawca":
        for lok in reg["lokale"]:
            cost = _money(lok["m2"] * price)
            extra = (Decimal(railing) if railing else Decimal(0)) + \
                (FLASHING_MB_PER_BALCONY * Decimal(flashing) if flashing else Decimal(0))
            annex.append({**lok, "plyta": cost, "pozostale": _money(extra), "razem": cost + _money(extra)})
    return {**spec, "k": k, "net": net, "vat_rate": rate, "vat": vat, "gross": net + vat, "price_per_m2": price,
            "annex": annex, "m2_total": reg["m2_total"], "lokale": len(reg["lokale"]),
            "railing": railing, "flashing": flashing}


def _votes(c: _Crm) -> list[dict[str, Any]]:
    """Per lokal of Jaśminowa 8: vote (or None), channel and date, as of 16 May 2027."""
    rng = random.Random(VOTE_SEED)
    out = []
    for lok in c.lokale(7):
        n = lok["numer"]
        if n in VOTE_FIXED:
            g = VOTE_FIXED[n]
        else:
            x = rng.random()
            g = None if x < 0.38 else ("za" if x < 0.84 else ("przeciw" if x < 0.95 else "wstrzymuje"))
        day = None
        kanal = None
        if g:
            day = VOTE_DAY_FIXED.get(n) or UCHWALA["zawiadomienie"] + timedelta(days=1 + (n * 7) % 11)
            kanal = "karta" if (not lok["email"] or n % 4 == 0) else "email"
        out.append({"numer_lokalu": n, "wlasciciel": lok["wlasciciel"], "udzial": lok["udzial"],
                    "m2_lokalu": lok["m2_lokalu"], "glos": g, "kanal": kanal, "data": day})
    return out


def vote_totals(votes: list[dict[str, Any]]) -> dict[str, Any]:
    total = sum((v["udzial"] for v in votes), Decimal(0))
    res: dict[str, Any] = {"lokale": len(votes), "oddane": sum(1 for v in votes if v["glos"])}
    for g in ("za", "przeciw", "wstrzymuje"):
        share = sum((v["udzial"] for v in votes if v["glos"] == g), Decimal(0))
        res[g] = {"glosy": sum(1 for v in votes if v["glos"] == g),
                  "udzial_proc": (share / total * 100).quantize(Decimal("0.01"))}
    return res


# ---------------------------------------------------------------- documents

def _resolution_pdf(c: _Crm, r: dict[str, Any]) -> bytes:
    case = CASES[r["case"]]
    to = _case_to(c, r["case"])
    zarzad = c.zarzad(to["wspolnota_id"])
    reg = _register(c.crm, case["spec"])
    pdf = _CasePdf(f"Uchwała Zarządu nr {r['nr']}", to["nazwa"], scan=True)
    pdf.text_line(to["nazwa"].upper(), size=9, bold=True, align="C")
    pdf.text_line(f"{to['adres']} · NIP {to['nip']}", size=8, align="C")
    pdf.gap(6)
    pdf.text_line(f"UCHWAŁA NR {r['nr']}", size=14, bold=True, align="C", h=7)
    pdf.text_line(f"Zarządu {to['nazwa'].replace('Wspólnota Mieszkaniowa', 'Wspólnoty Mieszkaniowej')}",
                  size=11, align="C", h=6)
    pdf.text_line(f"z dnia {_pl_date(r['data'])}", size=11, align="C", h=6)
    pdf.gap(2)
    pdf.text_line(f"w sprawie realizacji remontu balkonów w budynku przy {_where(to)}, "
                  f"piony {_piony(case['spec'])}", size=10.5, bold=True, align="C")
    pdf.gap(4)
    pdf.text_line(f"Na podstawie art. 21 ust. 1 i art. 22 ust. 1 ustawy z dnia 24 czerwca 1994 r. o własności "
                  f"lokali oraz planu gospodarczego przyjętego uchwałą właścicieli lokali nr {r['plan']} "
                  "Zarząd uchwala, co następuje:", align="J")
    pdf.gap(2)
    paragraphs = [
        f"Zarząd postanawia przeprowadzić remont płyt balkonowych w pionach {_piony(case['spec'])} "
        f"({len(reg['lokale'])} balkonów, łącznie {_amt(reg['m2_total'])} m² według ewidencji) "
        f"ze środków funduszu remontowego, w terminie: {r['termin']}",
        f"Koszt remontu nie przekroczy {_amt(Decimal(r['budzet']))} zł netto.",
        "Właściciele lokali pokrywają 50% kosztu remontu płyty balkonowej przypisanej do ich lokalu, "
        "rozliczanego według powierzchni przyjętej w protokole odbioru.",
    ]
    if r["inspektor"]:
        paragraphs.append("Roboty będą prowadzone pod nadzorem inspektora nadzoru inwestorskiego z uprawnieniami "
                          "konstrukcyjno-budowlanymi, wybranego przez Zarząd spośród co najmniej dwóch ofert.")
    paragraphs += [
        "Zarząd upoważnia administratora do przeprowadzenia zapytań ofertowych, przygotowania projektów umów "
        "i zawiadomienia mieszkańców. Wybór wykonawcy i podpisanie umów pozostają w gestii Zarządu.",
        "Uchwała wchodzi w życie z dniem podjęcia.",
    ]
    for i, text in enumerate(paragraphs, start=1):
        pdf.text_line(f"§ {i}", bold=True, align="C")
        pdf.text_line(text, align="J")
        pdf.gap(1.5)
    names = [f"{z['imie_nazwisko']} – {z['funkcja']}" for z in zarzad[:2]]
    _sign_block(pdf, "Za Zarząd:", names, "", [], True, False,
                stamp_left=[to["nazwa"].upper(), "ZARZĄD", f"NIP {to['nip']}"])
    return _out(pdf)


def _email_pdf(title: str, frm: str, to: list[str], cc: list[str], when: datetime, subject: str,
               body: list[str], attachments: list[str] | None = None) -> bytes:
    pdf = _CasePdf(title, frm)
    pdf.set_font("DejaVu", "B", 9)
    pdf.set_text_color(90, 90, 90)
    pdf.cell(0, 5, "Wiadomość e-mail – wydruk", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)
    pdf.gap(1)
    pdf.text_line(subject, size=13, bold=True, h=6.5)
    pdf.gap(1)
    rows = [("Od:", frm), ("Do:", "; ".join(to))]
    if cc:
        rows.append(("DW:", "; ".join(cc)))
    rows.append(("Data:", f"{_pl_date(when.date())[:-3]}, {when:%H:%M}"))
    if attachments:
        rows.append(("Załączniki:", ", ".join(attachments)))
    for label, value in rows:
        pdf.set_font("DejaVu", "B", 9)
        pdf.cell(24, 5, label)
        pdf.set_font("DejaVu", "", 9)
        pdf.multi_cell(0, 5, value, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.gap(2)
    pdf.set_draw_color(180, 180, 180)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.set_draw_color(0, 0, 0)
    pdf.gap(4)
    for para in body:
        pdf.text_line(para, size=10, h=5.2)
        pdf.gap(2.5)
    return _out(pdf)


def _contract_pdf(c: _Crm, ct: dict[str, Any], variant: str) -> bytes:
    """variant: projekt (draft), osobiscie (signed by all, scanned), zarzad / wykonawca (one party's copy)."""
    to = _case_to(c, ct["case"])
    case = CASES[ct["case"]]
    k = ct["k"]
    zarzad = c.zarzad(to["wspolnota_id"])[:2]
    scan = variant != "projekt"
    pdf = _CasePdf(f"Umowa {ct['numer']}", to["nazwa"], scan=scan, draft=variant == "projekt")
    pdf.text_line(f"UMOWA NR {ct['numer']}", size=14, bold=True, align="C", h=7)
    pdf.text_line("o roboty budowlane" if ct["rola"] == "wykonawca" else "o pełnienie nadzoru inwestorskiego",
                  size=11, align="C", h=6)
    when = "………………… 2027 r." if variant == "projekt" else _pl_date(ct["data"])
    pdf.gap(2)
    pdf.text_line(f"zawarta w Warszawie w dniu {when} pomiędzy:", size=10)
    pdf.gap(1)
    pdf.text_line(f"{to['nazwa']}, {to['adres']}, NIP {to['nip']}, reprezentowaną przez Zarząd: "
                  + ", ".join(f"{z['imie_nazwisko']} – {z['funkcja']}" for z in zarzad)
                  + ", zwaną dalej Zamawiającym,", size=9.5, align="J")
    pdf.text_line("a", size=9.5)
    role = "Wykonawcą" if ct["rola"] == "wykonawca" else "Inspektorem"
    pdf.text_line(f"{k['nazwa']}, ul. {k['ulica']} {k['numer']}, {k['kod_pocztowy']} {k['miasto']}, NIP {k['nip']}, "
                  f"reprezentowaną przez: {k['osoba_kontaktowa']}, zwaną dalej {role}.", size=9.5, align="J")
    pdf.gap(2)
    start, end = ct["termin"]
    if ct["rola"] == "wykonawca":
        scope = (f"Zamawiający zleca, a Wykonawca przyjmuje do wykonania remont płyt balkonowych w budynku przy "
                 f"{_where(to)}, piony {_piony(case['spec'])}, {ct['lokale']} balkonów o łącznej powierzchni "
                 f"{_amt(ct['m2_total'])} m². {SLAB_SCOPE}")
        if ct["railing"]:
            scope += " Zakres obejmuje także wymianę balustrad i obróbki blacharskie."
        paras = [
            scope,
            f"Termin rozpoczęcia robót: {start}. Termin zakończenia: {end}.",
            f"Wynagrodzenie kosztorysowe: {_amt(ct['net'])} zł netto, powiększone o VAT "
            f"{_pl_number(ct['vat_rate'], 0)}% ({_amt(ct['vat'])} zł), razem {_amt(ct['gross'])} zł brutto. "
            f"Cena 1 m² płyty: {_amt(ct['price_per_m2'])} zł netto. Rozliczenie według m² przyjętych "
            "w protokole odbioru; ilości i ceny dla lokali określa załącznik nr 1.",
            "Wykonawca zawiadamia administratora o przeszkodach w dostępie do balkonów. Roboty zanikające "
            "zgłasza do odbioru inspektorowi nadzoru lub administratorowi.",
            "Gwarancja: 5 lat od odbioru końcowego. Kara umowna za zwłokę: 0,1% wynagrodzenia netto "
            "za każdy dzień.",
            "Płatność: przelew w terminie 14 dni od doręczenia faktury wystawionej po odbiorze końcowym.",
        ]
    else:
        paras = [
            f"Zamawiający zleca pełnienie funkcji inspektora nadzoru inwestorskiego w specjalności "
            f"konstrukcyjno-budowlanej przy remoncie płyt balkonowych w budynku przy {_where(to)}, "
            f"piony {_piony(case['spec'])}. Inspektor posiada uprawnienia nr {k['uprawnienia']}.",
            f"Nadzór trwa od przekazania placu budowy ({start}) do odbioru końcowego (planowo {end}).",
            f"Wynagrodzenie ryczałtowe: {_amt(ct['net'])} zł netto, powiększone o VAT "
            f"{_pl_number(ct['vat_rate'], 0)}%, razem {_amt(ct['gross'])} zł brutto.",
            "Inspektor kontroluje roboty co najmniej raz w tygodniu oraz przy robotach zanikających, potwierdza "
            "obmiary i uczestniczy w odbiorze końcowym.",
            "Płatność: przelew w terminie 14 dni od doręczenia faktury wystawionej po odbiorze końcowym.",
        ]
    paras.append("Zmiany umowy wymagają formy pisemnej pod rygorem nieważności. Umowę sporządzono "
                 "w trzech jednobrzmiących egzemplarzach.")
    for i, text in enumerate(paras, start=1):
        pdf.text_line(f"§ {i}", size=9.5, bold=True, align="C", h=4.8)
        pdf.text_line(text, size=9.5, align="J", h=4.8)
        pdf.gap(1)
    if variant == "osobiscie":
        pdf.gap(1)
        pdf.text_line(f"Podpisano osobiście dnia {_pl_date(ct['data'])}, miejsce: {ct['miejsce']}.", size=9,
                      bold=True)
    sign_z = variant in ("osobiscie", "zarzad")
    sign_k = variant in ("osobiscie", "wykonawca")
    _sign_block(pdf, "Zamawiający", [z["imie_nazwisko"] for z in zarzad],
                "Wykonawca" if ct["rola"] == "wykonawca" else "Inspektor", [k["osoba_kontaktowa"]], sign_z, sign_k,
                stamp_left=[to["nazwa"].upper(), "ZARZĄD"])
    if variant in ("zarzad", "wykonawca"):
        who = "Zarząd" if variant == "zarzad" else k["nazwa"]
        pdf.text_line(f"Egzemplarz podpisany przez: {who}. Odesłany e-mailem jako skan.", size=8.5)
    if ct["annex"]:
        pdf.add_page()
        pdf.text_line(f"Załącznik nr 1 do umowy nr {ct['numer']}", size=12, bold=True, h=6)
        pdf.text_line("Lokale, powierzchnie balkonów i wynagrodzenie (netto)", size=10)
        pdf.gap(3)
        pdf.set_font("DejaVu", "", 8.5)
        heading = FontFace(emphasis="BOLD", fill_color=(232, 232, 232))
        cols = ["Lokal", "Pion", "Piętro", "m² płyty", "Płyta [zł]", "Balustrada i obróbki [zł]", "Razem [zł]"]
        with pdf.table(col_widths=(14, 12, 14, 18, 24, 34, 24), line_height=5, headings_style=heading,
                       text_align=("CENTER", "CENTER", "CENTER", "RIGHT", "RIGHT", "RIGHT", "RIGHT")) as table:
            row = table.row()
            for h in cols:
                row.cell(h)
            for a in ct["annex"]:
                row = table.row()
                for v in (str(a["numer_lokalu"]), str(a["pion"]), str(a["pietro"]), _pl_number(a["m2"]),
                          _pl_number(a["plyta"]), _pl_number(a["pozostale"]) if a["pozostale"] else "–",
                          _pl_number(a["razem"])):
                    row.cell(v)
        pdf.gap(3)
        lok_sum = sum((a["razem"] for a in ct["annex"]), Decimal(0))
        pdf.text_line(f"Suma pozycji lokali: {_amt(lok_sum)} zł netto.", size=9.5, bold=True)
        if lok_sum != ct["net"]:
            pdf.text_line(f"Pozostała część wynagrodzenia ({_amt(ct['net'] - lok_sum)} zł netto) "
                          "to pozycje wspólne (rusztowania, zabezpieczenie terenu).", size=9)
    return _out(pdf)


def _notice_pdf(c: _Crm, n: dict[str, Any], contractor: dict[str, Any], admin: str) -> bytes:
    to = _case_to(c, n["case"])
    case = CASES[n["case"]]
    name, phone = ADMINS[admin]
    pdf = _CasePdf("Ogłoszenie – remont balkonów", to["nazwa"])
    pdf.gap(4)
    pdf.text_line("OGŁOSZENIE", size=26, bold=True, align="C", h=12)
    pdf.text_line("REMONT BALKONÓW", size=16, bold=True, align="C", h=8)
    pdf.gap(4)
    pdf.text_line(f"Szanowni Mieszkańcy budynku przy {_where(to)},", size=12, h=6)
    pdf.gap(2)
    pdf.text_line(f"informujemy, że w dniach {_pl_date(n['start'])[:-3]} – {_pl_date(n['koniec'])} firma "
                  f"{contractor['nazwa']} przeprowadzi remont płyt balkonowych w pionach "
                  f"{_piony(case['spec'])} ({n['kolejnosc']}).", size=12, h=6, align="J")
    pdf.gap(4)
    pdf.text_line("Prosimy o:", size=12, bold=True, h=6)
    day_before = _pl_date(n["start"] - timedelta(days=1))
    for item in (f"opróżnienie balkonu z donic, mebli i rzeczy osobistych do {day_before};",
                 "demontaż anten, suszarek i osłon przymocowanych do balustrad;",
                 "zgłoszenie zabudów i szkleń balkonu – ustalimy sposób prowadzenia robót;",
                 "potwierdzenie gotowości balkonu: e-mailem, telefonicznie lub kartką w skrzynce administracji."):
        pdf.text_line(f"•  {item}", size=11.5, h=6)
    pdf.gap(3)
    pdf.text_line("W czasie robót prosimy nie przebywać na balkonach i pod rusztowaniem. Roboty trwają "
                  "w dni robocze w godzinach 8:00–17:00.", size=11.5, h=6, align="J")
    pdf.gap(6)
    pdf.text_line(f"Kontakt: administrator {name}, tel. {phone}", size=12, bold=True, h=6)
    pdf.gap(10)
    pdf.text_line(f"Zarząd {to['nazwa'].replace('Wspólnota Mieszkaniowa', 'Wspólnoty Mieszkaniowej')}", align="R")
    pdf.text_line(f"Warszawa, {_pl_date(n['data'])}", size=9, align="R")
    return _out(pdf)


def _protocol_pdf(c: _Crm, p: dict[str, Any], ct: dict[str, Any], inspector: dict[str, Any] | None,
                  admin: str) -> tuple[bytes, list[dict[str, Any]]]:
    to = _case_to(c, p["case"])
    case = CASES[p["case"]]
    k = ct["k"]
    zarzad = c.zarzad(to["wspolnota_id"])
    title = ("PROTOKÓŁ PRZEKAZANIA PLACU BUDOWY" if p["rodzaj"] == "otwarcie"
             else "PROTOKÓŁ ODBIORU KOŃCOWEGO ROBÓT")
    pdf = _CasePdf(title.capitalize(), to["nazwa"], scan=True)
    pdf.text_line(title, size=13, bold=True, align="C", h=7)
    pdf.text_line(f"do umowy nr {ct['numer']} z dnia {_pl_date(ct['data'])}", size=10, align="C")
    pdf.gap(3)
    pdf.text_line(f"Data: {_pl_date(p['data'])}    Miejsce: {p['miejsce']}", size=10, bold=True)
    pdf.text_line(f"Przedmiot: remont płyt balkonowych, {_where(to)}, piony {_piony(case['spec'])}.", size=10)
    pdf.gap(2)
    pdf.text_line("Obecni:", size=10, bold=True)
    present = [f"Zamawiający: {zarzad[0]['imie_nazwisko']} ({zarzad[0]['funkcja']}), "
               f"administrator {ADMINS[admin][0]}",
               f"Wykonawca: {k['osoba_kontaktowa']} ({k['nazwa']})"]
    if inspector:
        present.append(f"Inspektor nadzoru: {inspector['osoba_kontaktowa']} ({inspector['nazwa']}, "
                       f"upr. {inspector['uprawnienia']})")
    for line in present:
        pdf.text_line(f"•  {line}", size=9.5)
    pdf.gap(2)
    rows: list[dict[str, Any]] = []
    if p["rodzaj"] == "otwarcie":
        pdf.text_line("Ustalenia:", size=10, bold=True)
        for i, item in enumerate(("Zamawiający przekazuje Wykonawcy plac budowy wraz z dostępem do balkonów "
                                  "w pionach "
                     f"{_piony(case['spec'])} oraz punkt poboru wody i energii w piwnicy.",
                     "Wykonawca ustawia rusztowanie i ogrodzenie terenu; za bezpieczeństwo na placu budowy "
                     "odpowiada Wykonawca.",
                     "Balkony gotowe do robót według listy gotowości administratora; lokale z przeszkodą "
                     "Wykonawca zgłasza administratorowi tego samego dnia.",
                     "Odbiory robót zanikających (zbrojenie, hydroizolacja) zgłaszane z jednodniowym wyprzedzeniem.",
                     f"Planowany termin zakończenia: {ct['termin'][1]}."), start=1):
            pdf.text_line(f"{i}. {item}", size=9.5, align="J")
    else:
        reg = _register(c.crm, case["spec"])
        pdf.text_line("Odebrane powierzchnie płyt balkonowych:", size=10, bold=True)
        pdf.gap(1)
        pdf.set_font("DejaVu", "", 8.5)
        heading = FontFace(emphasis="BOLD", fill_color=(225, 223, 216))
        with pdf.table(col_widths=(14, 12, 14, 22, 22, 70), line_height=4.8, headings_style=heading,
                       text_align=("CENTER", "CENTER", "CENTER", "RIGHT", "RIGHT", "LEFT")) as table:
            r = table.row()
            for h in ("Lokal", "Pion", "Piętro", "m² z umowy", "m² przyjęte", "Uwagi"):
                r.cell(h)
            for lok in reg["lokale"]:
                delta, note = p["rozne"].get((lok["pion"], lok["pietro"]), (Decimal(0), ""))
                accepted = lok["m2"] + delta
                rows.append({"numer_lokalu": lok["numer_lokalu"], "m2_umowa": lok["m2"], "m2_przyjete": accepted,
                             "uwagi": note})
                r = table.row()
                for v in (str(lok["numer_lokalu"]), str(lok["pion"]), str(lok["pietro"]), _pl_number(lok["m2"]),
                          _pl_number(accepted), note):
                    r.cell(v)
        total = sum((x["m2_przyjete"] for x in rows), Decimal(0))
        pdf.gap(2)
        pdf.text_line(f"Razem przyjęto: {_amt(total)} m² (wg umowy {_amt(reg['m2_total'])} m²). "
                      "Roboty wykonano zgodnie z umową; usterek istotnych nie stwierdzono. Okres gwarancji "
                      f"biegnie od {_pl_date(p['data'])}.", size=9.5, align="J")
    pdf.gap(1)
    pdf.text_line(f"Podpisano osobiście dnia {_pl_date(p['data'])}, miejsce: {p['miejsce']}.", size=9, bold=True)
    right = [k["osoba_kontaktowa"]] + ([inspector["osoba_kontaktowa"]] if inspector else [])
    _sign_block(pdf, "Zamawiający", [zarzad[0]["imie_nazwisko"], ADMINS[admin][0]],
                "Wykonawca" + (" / Inspektor" if inspector else ""), right, True, True)
    return _out(pdf), rows


def _uchwala_draft_pdf(c: _Crm) -> bytes:
    to = _addressee(c.crm, 7)
    u = UCHWALA
    pdf = _CasePdf(f"Projekt uchwały nr {u['nr']}", to["nazwa"], draft=True)
    pdf.text_line("PROJEKT", size=9, bold=True, align="R")
    pdf.text_line(f"UCHWAŁA NR {u['nr']}", size=14, bold=True, align="C", h=7)
    pdf.text_line("Właścicieli lokali Wspólnoty Mieszkaniowej Jaśminowa 8", size=11, align="C", h=6)
    pdf.text_line("z dnia ………………… 2027 r.", size=11, align="C", h=6)
    pdf.gap(2)
    pdf.text_line(f"w sprawie {u['tytul']}", size=10.5, bold=True, align="C")
    pdf.gap(4)
    pdf.text_line("Na podstawie art. 13 ust. 2, art. 15 ust. 1 i art. 22 ust. 3 pkt 3 ustawy z dnia 24 czerwca "
                  "1994 r. o własności lokali właściciele lokali uchwalają, co następuje:", align="J")
    pdf.gap(2)
    for i, text in enumerate((
        f"Od {_pl_date(u['od'])} zaliczka na fundusz remontowy wynosi {u['na']} zł miesięcznie za 1 m² "
        f"powierzchni użytkowej lokalu (dotychczas {u['z']} zł).",
        "Zwiększone wpłaty przeznacza się na remont balkonów w pionach 6–16 budynku przy ul. Jaśminowej 8, "
        "planowany na lata 2028–2029, o szacunkowym koszcie 210 000 zł netto.",
        "Wykonanie uchwały powierza się Zarządowi Wspólnoty.",
        "Uchwała wchodzi w życie z dniem podjęcia.",
    ), start=1):
        pdf.text_line(f"§ {i}", bold=True, align="C")
        pdf.text_line(text, align="J")
        pdf.gap(1.5)
    pdf.gap(2)
    pdf.text_line("Uzasadnienie", size=11, bold=True, h=6)
    pdf.text_line("Remont balkonów w pionach 1–5 (2027 r.) pokazał, że płyty w pozostałych pionach wymagają "
                  "naprawy w ciągu dwóch lat. Przy obecnej zaliczce fundusz remontowy pokryje około 40% "
                  "szacowanego kosztu. Podwyżka o 0,80 zł/m² pozwoli sfinansować remont bez kredytu; dla lokalu "
                  "o powierzchni 50 m² oznacza to 40 zł miesięcznie więcej.", align="J")
    pdf.gap(2)
    pdf.text_line("Głosowanie w trybie indywidualnego zbierania głosów. Uchwała zostaje podjęta, gdy za jej "
                  "przyjęciem opowie się większość właścicieli liczona według udziałów.", size=9, align="J")
    return _out(pdf)


def _uchwala_notice_pdf(c: _Crm, admin: str) -> bytes:
    to = _addressee(c.crm, 7)
    u = UCHWALA
    name, phone = ADMINS[admin]
    pdf = _CasePdf("Zawiadomienie o głosowaniu", to["nazwa"])
    pdf.gap(4)
    pdf.text_line("ZAWIADOMIENIE", size=24, bold=True, align="C", h=11)
    pdf.text_line("o głosowaniu nad uchwałą właścicieli", size=14, align="C", h=7)
    pdf.gap(4)
    pdf.text_line("Szanowni Właściciele lokali przy ul. Jaśminowej 8,", size=12, h=6)
    pdf.gap(2)
    pdf.text_line(f"Zarząd Wspólnoty zaprasza do głosowania nad uchwałą nr {u['nr']} w sprawie {u['tytul']} "
                  f"(z {u['z']} zł na {u['na']} zł za 1 m² miesięcznie, od {_pl_date(u['od'])}). "
                  "Projekt uchwały i karta do głosowania są w załączeniu oraz w gablocie na parterze.",
                  size=11.5, h=6, align="J")
    pdf.gap(3)
    pdf.text_line(f"Głosy przyjmujemy do {_pl_date(u['termin'])}:", size=12, bold=True, h=6)
    for item in ("kartą wrzuconą do skrzynki administracji na parterze,",
                 "skanem lub zdjęciem podpisanej karty wysłanym e-mailem do administratora,",
                 "osobiście u członków Zarządu (lok. 3, 40 i 42)."):
        pdf.text_line(f"•  {item}", size=11.5, h=6)
    pdf.gap(3)
    pdf.text_line("O wyniku głosowania zawiadomimy każdego właściciela na piśmie i e-mailem.", size=11.5, h=6)
    pdf.gap(6)
    pdf.text_line(f"Kontakt: administrator {name}, tel. {phone}", size=12, bold=True, h=6)
    pdf.gap(10)
    pdf.text_line("Zarząd Wspólnoty Mieszkaniowej Jaśminowa 8", align="R")
    pdf.text_line(f"Warszawa, {_pl_date(u['zawiadomienie'])}", size=9, align="R")
    return _out(pdf)


def _card(pdf: _CasePdf, vote: dict[str, Any] | None, lok: dict[str, Any] | None) -> None:
    u = UCHWALA
    pdf.text_line("KARTA DO GŁOSOWANIA", size=16, bold=True, align="C", h=8)
    pdf.text_line(f"nad uchwałą nr {u['nr']} Właścicieli lokali Wspólnoty Mieszkaniowej Jaśminowa 8", size=10,
                  align="C")
    pdf.text_line(f"w sprawie {u['tytul']}", size=10, align="C")
    pdf.gap(6)
    fields = [("Numer lokalu:", str(lok["numer"]) if lok else ""),
              ("Właściciel:", lok["wlasciciel"] if lok else ""),
              ("Udział w nieruchomości:", f"{lok['udzial']:.6f}".replace(".", ",") if lok else "")]
    for label, value in fields:
        pdf.set_font("DejaVu", "B", 10.5)
        pdf.cell(70, 9, label)
        pdf.set_font("DejaVu", "", 11)
        y = pdf.get_y() + 7
        pdf.set_draw_color(150, 150, 150)
        pdf.line(pdf.l_margin + 70, y, pdf.w - pdf.r_margin, y)
        if value:
            pdf.set_text_color(*INK)
        pdf.cell(0, 9, value, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_text_color(0, 0, 0)
    pdf.gap(6)
    pdf.text_line("Oddaję głos (postaw znak X w jednej kratce):", size=10.5, bold=True)
    pdf.gap(3)
    for key, label in (("za", "ZA"), ("przeciw", "PRZECIW"), ("wstrzymuje", "WSTRZYMUJĘ SIĘ")):
        x, y = pdf.l_margin + 10, pdf.get_y()
        pdf.set_draw_color(0, 0, 0)
        pdf.rect(x, y, 9, 9)
        if vote and vote["glos"] == key:
            pdf.set_draw_color(*INK)
            pdf.set_line_width(0.7)
            pdf.line(x + 1.5, y + 1.5, x + 7.8, y + 7.6)
            pdf.line(x + 7.6, y + 1.2, x + 1.4, y + 7.9)
            pdf.set_line_width(0.2)
            pdf.set_draw_color(0, 0, 0)
        pdf.set_xy(x + 14, y + 1)
        pdf.set_font("DejaVu", "B", 12)
        pdf.cell(0, 7, label, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.gap(5)
    pdf.gap(8)
    y = pdf.get_y() + 12
    col = (pdf.w - pdf.l_margin - pdf.r_margin) / 2
    if vote:
        pdf.set_xy(pdf.l_margin + 10, y - 6)
        pdf.set_text_color(*INK)
        pdf.set_font("DejaVu", "", 11)
        pdf.cell(col - 20, 5, vote["data"].strftime("%d.%m.%Y"), align="C")
        pdf.set_text_color(0, 0, 0)
        _ink(pdf, pdf.l_margin + col + 16, y - 3, vote["wlasciciel"])
    pdf.set_draw_color(150, 150, 150)
    pdf.line(pdf.l_margin + 6, y, pdf.l_margin + col - 10, y)
    pdf.line(pdf.l_margin + col + 6, y, pdf.w - pdf.r_margin - 6, y)
    pdf.set_draw_color(0, 0, 0)
    pdf.set_font("DejaVu", "", 8)
    pdf.set_xy(pdf.l_margin, y + 1)
    pdf.cell(col, 4, "data", align="C")
    pdf.cell(col, 4, "czytelny podpis właściciela", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.gap(10)
    pdf.text_line(f"Kartę należy oddać do {_pl_date(u['termin'])} Głos oddany po terminie nie jest liczony.",
                  size=8.5, align="C")


def _cards_blank_pdf() -> bytes:
    pdf = _CasePdf("Karta do głosowania – wzór", "Wspólnota Mieszkaniowa Jaśminowa 8")
    _card(pdf, None, None)
    return _out(pdf)


def _cards_scan_pdf(c: _Crm, votes: list[dict[str, Any]]) -> bytes:
    by = {v["numer_lokalu"]: v for v in votes}
    lokale = {lok["numer"]: lok for lok in c.lokale(7)}
    pdf = _CasePdf("Karty do głosowania – skan", "Wspólnota Mieszkaniowa Jaśminowa 8", scan=True)
    for i, n in enumerate(PAPER_CARDS):
        if i:
            pdf.add_page()
        _card(pdf, by[n], lokale[n])
    return _out(pdf)


# ---------------------------------------------------------------- all case documents

def case_documents(plus_address: Callable[[str], str],
                   settlement_contracts: list[dict[str, Any]]) -> tuple[list[tuple[str, bytes, dict[str, Any]]],
                                                                        dict[str, Any]]:
    """Every case file as (file name, bytes, manifest entry), plus extra figures for the seed."""
    c = _Crm(plus_address)
    files: list[tuple[str, bytes, dict[str, Any]]] = []

    def add(name: str, content: bytes, projekt: str, krok: str, rodzaj: str, tytul: str, dodal: str,
            dodano: datetime, **extra: Any) -> None:
        files.append((name, content, {"projekt": projekt, "krok": krok, "rodzaj": rodzaj, "tytul": tytul,
                                      "dodal": dodal, "dodano": dodano.isoformat(timespec="minutes"), **extra}))

    owner = {"L14": "bolek", "G27": "bolek", "J8": "bolek", "S3": "lolek", "S5": "bolek", "UCH": "lolek"}

    # 1.1 board resolutions
    for r in RESOLUTIONS:
        tag = CASES[r["case"]]["tag"]
        add(f"uchwala_zarzadu_{r['nr'].replace('/', '-')}_{tag}.pdf", _resolution_pdf(c, r), r["case"], "1.1",
            "uchwala_zarzadu", f"Uchwała Zarządu nr {r['nr']} z {_pl_date(r['data'])}", owner[r["case"]],
            r["dodano"])

    # 1.2 offers (offers that came back by email are attached to the step that sent the inquiry)
    offers: dict[tuple[str, int], dict[str, Any]] = {}
    for spec in CASE_OFFERS:
        doc = _offer(c, spec)
        offers[(spec["case"], spec["kontrahent_id"])] = doc
        k = _kontrahent(c.crm, spec["kontrahent_id"])
        add(doc["file"], _contractor_pdf(doc, k, _case_to(c, spec["case"])), spec["case"], "1.2", "oferta_wykonawca",
            f"Oferta {doc['number']} – {doc['company']}", "system",
            datetime.combine(spec["data"], datetime.min.time()).replace(hour=9, minute=30), nadawca=k["email"],
            cena_m2=str(doc["price_per_m2"]), netto=str(doc["net"]), brutto=str(doc["gross"]))
    for spec in G27_INSPECTOR_OFFERS:
        doc = _inspector_offer(c, spec)
        k = _kontrahent(c.crm, spec["kontrahent_id"])
        add(doc["file"], _inspector_pdf(doc, k, _case_to(c, "G27")), "G27", "1.5", "oferta_inspektor",
            f"Wycena nadzoru {doc['number']} – {doc['company']}", "bolek",
            datetime.combine(spec["data"], datetime.min.time()).replace(hour=15), netto=str(doc["net"]))

    # board choice emails (1.4 / 1.6) and other zarząd emails
    def zemail(case: str) -> tuple[dict[str, str], list[str]]:
        to = _case_to(c, case)
        z = c.zarzad(to["wspolnota_id"])
        return z[0], [x["email"] for x in z[1:]]

    admin_addr = {a: f"{ADMINS[a][0]} <{c.admin_email(a)}>" for a in ADMINS}
    pres, cc = zemail("L14")
    add("email_zarzad_wybor_inspektora_lipowa14.pdf", _email_pdf(
        "Wybór inspektora – Lipowa 14", f"{pres['imie_nazwisko']} <{pres['email']}>", [admin_addr["lolek"]],
        cc + [c.admin_email("bolek")], datetime(2027, 5, 11, 15, 12),
        "Re: Wyceny inspektora nadzoru – balkony Lipowa 14",
        ["Dzień dobry,",
         "Zarząd po zapoznaniu się z dwiema wycenami wybiera Nadzór Techniczny Elżbieta Sowa "
         "(5 800 zł netto, ryczałt). Prosimy, aby inspektor był obecny przy każdym odbiorze zbrojenia, "
         "nawet jeśli wypadnie to poza harmonogramem wizyt co 10 dni.",
         "Wybór wykonawcy zrobimy po otrzymaniu porównania ofert.",
         f"Pozdrawiam\n{pres['imie_nazwisko']}\nPrezes Zarządu WM Lipowa 14"]),
        "L14", "1.6", "email_zarzadu", "Decyzja zarządu: wybór inspektora", "lolek", datetime(2027, 5, 11, 15, 25))

    figs = {ct["numer"]: _contract_figures(c, ct, offers, settlement_contracts) for ct in CONTRACTS}

    choice_emails = (
        ("G27", datetime(2026, 12, 10, 18, 40), "bolek", "Re: Porównanie ofert – balkony Grabowa 27",
         ["Dzień dobry,",
          "Zarząd wybiera ofertę BetonTech Sp. z o.o. (650 zł netto za 1 m² płyty, gwarancja 5 lat) "
          "oraz na inspektora nadzoru Kontrolę Budowlaną Piotr Gil (4 200 zł netto).",
          "Prosimy o projekty obu umów do końca stycznia. W umowie z wykonawcą prosimy o karę 0,1% dziennie.",
          "Pozdrawiam"], ("1.4", "1.6")),
        ("J8", datetime(2027, 2, 24, 20, 3), "bolek", "Re: Porównanie ofert – balkony Jaśminowa 8, piony 1–5",
         ["Dzień dobry,",
          "Zarząd wybiera ofertę Fasadex s.c. – najniższa cena za m² i roboty z podnośnika, bez rusztowań.",
          "Prosimy o projekt umowy z terminem startu w pierwszej połowie czerwca.",
          "Pozdrawiam"], ("1.4",)),
        ("S3", datetime(2026, 5, 20, 17, 55), "lolek", "Re: Porównanie ofert – balkony Sasanki 3",
         ["Dzień dobry,",
          "Zarząd wybiera ofertę Renowa Budownictwo Sp. j. (670 zł netto za 1 m²). Roboty po wakacjach, "
          "od 1 września.",
          "Pozdrawiam"], ("1.4",)),
    )
    for case, when, admin, subject, body, steps in choice_emails:
        pres, cc = zemail(case)
        body = body[:-1] + [f"{body[-1]}\n{pres['imie_nazwisko']}\nPrezes Zarządu"]
        content = _email_pdf(subject, f"{pres['imie_nazwisko']} <{pres['email']}>", [admin_addr[admin]], cc, when,
                             subject, body)
        for st in steps:
            add(f"email_zarzad_wybor_{CASES[case]['tag']}.pdf", content, case, st, "email_zarzadu",
                "Decyzja zarządu: wybór wykonawcy" if st == "1.4" else "Decyzja zarządu: wybór inspektora",
                admin, when + timedelta(minutes=50))

    # contracts: draft (2.3 / 2.4), signed in person (scan) or by email (each party's copy)
    for ct in CONTRACTS:
        f = figs[ct["numer"]]
        slug = ct["numer"].replace("/", "-")
        step_prep = "2.3" if ct["rola"] == "wykonawca" else "2.4"
        step_sign = "3.1" if ct["rola"] == "wykonawca" else "3.2"
        who = owner[ct["case"]]
        add(f"projekt_umowy_{slug}.pdf", _contract_pdf(c, f, "projekt"), ct["case"], step_prep, "projekt_umowy",
            f"Projekt umowy {ct['numer']}", who, ct["projekt_dodano"], wartosc_netto=str(f["net"]),
            kontrahent_id=ct["kontrahent_id"])
        if ct["podpis"] == "osobiscie":
            add(f"umowa_{slug}_podpisana.pdf", _contract_pdf(c, f, "osobiscie"), ct["case"], step_sign, "umowa_skan",
                f"Umowa {ct['numer']} – skan podpisanej", who,
                datetime.combine(ct["data"], datetime.min.time()).replace(hour=16, minute=20),
                podpis={"sposob": "osobiscie", "data": ct["data"].isoformat(), "miejsce": ct["miejsce"]})
        else:
            to = _case_to(c, ct["case"])
            pres = c.zarzad(to["wspolnota_id"])[0]
            for party in ("wykonawca", "zarzad"):
                when = ct["zwrot"][party]
                sender = f["k"]["email"] if party == "wykonawca" else pres["email"]
                add(f"umowa_{slug}_podpis_{party}.pdf", _contract_pdf(c, f, party), ct["case"], step_sign,
                    "umowa_podpis_email", f"Umowa {ct['numer']} – egzemplarz podpisany przez "
                    f"{'wykonawcę' if party == 'wykonawca' else 'zarząd'}", "system", when,
                    podpis={"sposob": "email", "strona": party, "nadawca": sender,
                            "wyslano": datetime.combine(ct["data"], datetime.min.time()).replace(hour=10).isoformat(
                                timespec="minutes"), "otrzymano": when.isoformat(timespec="minutes")})

    # 4.1 stairwell notices
    for n in NOTICES:
        k = _kontrahent(c.crm, CHOSEN[n["case"]])
        add(f"ogloszenie_{CASES[n['case']]['tag']}.pdf", _notice_pdf(c, n, k, owner[n["case"]]), n["case"], "4.1",
            "ogloszenie", "Ogłoszenie na klatkę – remont balkonów", owner[n["case"]], n["dodano"],
            data_startu=n["start"].isoformat())

    # 4.5 / 5.2 protocols, signed in person
    accepted: dict[str, list[dict[str, Any]]] = {}
    for p in PROTOCOLS:
        ct = next(f for f in figs.values() if f["case"] == p["case"] and f["rola"] == "wykonawca")
        insp = _kontrahent(c.crm, 8) if p["case"] == "G27" else None
        content, rows = _protocol_pdf(c, p, ct, insp, owner[p["case"]])
        name = f"protokol_{'otwarcia' if p['rodzaj'] == 'otwarcie' else 'odbioru'}_{CASES[p['case']]['tag']}.pdf"
        add(name, content, p["case"], p["krok"], f"protokol_{p['rodzaj']}",
            "Protokół przekazania placu budowy" if p["rodzaj"] == "otwarcie" else "Protokół odbioru końcowego",
            owner[p["case"]], p["dodano"],
            podpis={"sposob": "osobiscie", "data": p["data"].isoformat(), "miejsce": p["miejsce"]})
        if rows:
            accepted[p["case"]] = rows

    # 6.1 S3 invoice (KSeF XML) for the finished case: equals the contract
    s3 = figs["UM/SAS/2026/04"]
    offer = offers[("S3", 5)]
    to_s3 = _case_to(c, "S3")
    k5 = s3["k"]
    inv = {"date": S3_INVOICE["data"], "number": S3_INVOICE["numer"], "completion_date": S3_INVOICE["wykonanie"],
           "payment_due": S3_INVOICE["data"] + timedelta(days=14), "positions": offer["positions"],
           **_totals(offer["positions"], VAT_OFFER_CONTRACTOR), "seller_account": k5["rachunek"].replace(" ", "")}
    inv["split_payment"] = inv["gross"] > 15000
    add("faktura_wykonawca5_sasanki3.xml", _invoice_xml(inv, k5, to_s3), "S3", "6.1", "faktura",
        f"Faktura {S3_INVOICE['numer']} (KSeF)", "lolek", datetime(2026, 10, 26, 10, 15),
        netto=str(inv["net"]), brutto=str(inv["gross"]), umowa=s3["numer"], dzielona_z_wlascicielami=True)

    # S5: blocked by hand – the board's email
    pres, cc = zemail("S5")
    add("email_zarzad_wstrzymanie_sasanki5.pdf", _email_pdf(
        "Wstrzymanie – Sasanki 5", f"{pres['imie_nazwisko']} <{pres['email']}>", [admin_addr["bolek"]], cc,
        datetime(2027, 5, 3, 8, 47), "Balkony Sasanki 5 – wstrzymujemy do uchwały o finansowaniu",
        ["Dzień dobry,",
         "na zebraniu 29 kwietnia właściciele z budynku B poprosili o osobną uchwałę o finansowaniu remontu "
         "z funduszu remontowego. Do czasu jej podjęcia wstrzymujemy zapytania ofertowe.",
         "Projekt uchwały przygotujemy na czerwcowe zebranie; dam znać, gdy zapadnie decyzja.",
         f"Pozdrawiam\n{pres['imie_nazwisko']}\nPrezes Zarządu WM Sasanki 3"]),
        "S5", "1.1", "email_zarzadu", "Zarząd wstrzymuje projekt do uchwały o finansowaniu", "bolek",
        datetime(2027, 5, 3, 9, 0))

    # Uchwała właścicieli, WM Jaśminowa 8
    votes = _votes(c)
    add("projekt_uchwaly_3-2027_jasminowa8.pdf", _uchwala_draft_pdf(c), "UCH", "1.1", "projekt_uchwaly",
        "Projekt uchwały nr 3/2027", "lolek", datetime(2027, 4, 30, 11, 0))
    pres, cc = zemail("J8")
    add("email_zarzad_akceptacja_uchwaly_jasminowa8.pdf", _email_pdf(
        "Akceptacja projektu uchwały", f"{pres['imie_nazwisko']} <{pres['email']}>", [admin_addr["lolek"]], cc,
        datetime(2027, 5, 4, 19, 26), "Re: Projekt uchwały 3/2027 – fundusz remontowy",
        ["Dzień dobry,",
         "Zarząd akceptuje projekt uchwały nr 3/2027 bez zmian. Proszę o rozesłanie zawiadomień z terminem "
         "głosowania do 21 maja. Karty od osób bez e-maila zbierzemy osobiście.",
         f"Pozdrawiam\n{pres['imie_nazwisko']}\nPrezes Zarządu WM Jaśminowa 8"]),
        "UCH", "1.2", "email_zarzadu", "Akceptacja zarządu", "lolek", datetime(2027, 5, 4, 19, 40))
    add("zawiadomienie_uchwala_3-2027_jasminowa8.pdf", _uchwala_notice_pdf(c, "lolek"), "UCH", "2.1",
        "zawiadomienie", "Zawiadomienie o głosowaniu", "lolek", datetime(2027, 5, 5, 9, 10))
    add("karta_glosowania_3-2027_jasminowa8.pdf", _cards_blank_pdf(), "UCH", "2.1", "karta_glosowania",
        "Karta do głosowania (wzór)", "lolek", datetime(2027, 5, 5, 9, 12))
    add("karty_glosowania_skan_jasminowa8.pdf", _cards_scan_pdf(c, votes), "UCH", "3.1", "karty_skan",
        "Karty do głosowania – lok. 21, 50, 54 (skan)", "lolek", datetime(2027, 5, 14, 16, 30))

    extra = {
        "umowy": [{"projekt": f["case"], "numer": f["numer"], "kontrahent_id": f["kontrahent_id"],
                   "data": f["data"], "wartosc_netto": f["net"], "stawka_vat": f["vat_rate"], "brutto": f["gross"],
                   "podpis": f["podpis"]} for f in figs.values()],
        "m2_przyjete": accepted,
        "uchwala_glosy": votes,
        "uchwala_wynik_16_05": vote_totals(votes),
    }
    return files, extra
