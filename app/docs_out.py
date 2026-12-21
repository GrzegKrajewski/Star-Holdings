"""Documents (APP_SPEC 10): Załącznik nr 1 and the stairwell notice as PDF, the rozdzielnik as XLSX.

Every builder returns bytes and does no I/O beyond reading the bundled fonts. Every document says
"Dane syntetyczne". Amounts come from app.money and are never recomputed here.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import MethodReturnValue, XPos, YPos
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.money import CostResult, RozdzielnikResult, check_four_eyes, format_amount

FONT_DIR = Path(__file__).resolve().parent / "fonts"
FONT = "DejaVu"
SYNTHETIC = "Dane syntetyczne"

_HEADER_FILL = 220
_SUBTOTAL_FILL = 240


def _fmt_date(value: date | datetime) -> str:
    if isinstance(value, datetime):
        return f"{value:%d.%m.%Y %H:%M}"
    return f"{value:%d.%m.%Y}"


def _fmt_proc(rate: Decimal) -> str:
    """8 -> '8', 8.50 -> '8,5'."""
    text = format(rate.normalize(), "f")
    return text.replace(".", ",")


def _fmt_m2(value: Decimal) -> str:
    return format_amount(value, 2)


# ---------------------------------------------------------------------------------------------- PDF base


class _Pdf(FPDF):
    """A4 portrait with DejaVu (Polish letters) and the 'Dane syntetyczne' footer on every page."""

    def __init__(self, title: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.add_font(FONT, "", str(FONT_DIR / "DejaVuSans.ttf"))
        self.add_font(FONT, "B", str(FONT_DIR / "DejaVuSans-Bold.ttf"))
        self.set_margins(15, 15, 15)
        self.set_auto_page_break(auto=True, margin=20)
        self.set_title(title)
        self.set_creator("Remonty POC")
        self.set_lang("pl")
        self.on_new_page: Callable[[], None] | None = None  # e.g. repeat a table header

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font(FONT, "", 9)
        self.set_text_color(90)
        self.cell(0, 6, SYNTHETIC, align="L")
        self.set_x(self.l_margin)
        self.cell(0, 6, f"Strona {self.page_no()}/{{nb}}", align="R")
        self.set_text_color(0)

    def table_row(
        self,
        texts: Sequence[str],
        widths: Sequence[float],
        aligns: Sequence[str],
        *,
        bold: bool = False,
        fill: int | None = None,
        line_h: float = 6,
    ) -> None:
        """One bordered row; long text wraps and every cell takes the tallest cell's height."""
        self.set_font(FONT, "B" if bold else "", self.font_size_pt)
        # Measure with auto page break off: a dry run near the page bottom would otherwise simulate a break.
        auto, margin = self.auto_page_break, self.b_margin
        self.set_auto_page_break(auto=False)
        try:
            line_counts = [
                len(self.multi_cell(w, line_h, text, dry_run=True, output=MethodReturnValue.LINES)) or 1
                for w, text in zip(widths, texts, strict=True)
            ]
        finally:
            self.set_auto_page_break(auto=auto, margin=margin)
        height = line_h * max(line_counts)
        if self.will_page_break(height):
            self.add_page()
            if self.on_new_page is not None:
                self.on_new_page()
            self.set_font(FONT, "B" if bold else "", self.font_size_pt)
        x0, y0 = self.l_margin, self.get_y()
        x = x0
        if fill is not None:
            self.set_fill_color(fill)
        for w, text, align in zip(widths, texts, aligns, strict=True):
            self.rect(x, y0, w, height, style="DF" if fill is not None else "D")
            self.set_xy(x, y0)
            self.multi_cell(w, line_h, text, border=0, align=align, new_x=XPos.RIGHT, new_y=YPos.TOP)
            x += w
        self.set_xy(x0, y0 + height)

    def key_values(self, pairs: Sequence[tuple[str, str]], label_w: float = 32) -> None:
        for label, value in pairs:
            self.set_font(FONT, "B", 10)
            self.cell(label_w, 6, label)
            self.set_font(FONT, "", 10)
            self.multi_cell(0, 6, value, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def to_bytes(self) -> bytes:
        return bytes(self.output())


# ---------------------------------------------------------------------------------------------- Załącznik nr 1


def zalacznik_nr1_pdf(
    koszt: CostResult,
    *,
    projekt: str,
    wspolnota: str,
    wykonawca: str,
    data: date,
    umowa_nr: str | None = None,
) -> bytes:
    """Contract annex: lokale and m² per pion, price per m², cost per pion and in total (net, VAT, gross)."""
    pdf = _Pdf("Załącznik nr 1")
    pdf.alias_nb_pages()
    pdf.add_page()

    pdf.set_font(FONT, "B", 16)
    title = "Załącznik nr 1" + (f" do umowy nr {umowa_nr}" if umowa_nr else "")
    pdf.multi_cell(0, 8, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(FONT, "B", 12)
    pdf.cell(0, 7, "Zakres robót i wynagrodzenie", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)
    pdf.key_values(
        [
            ("Projekt", projekt),
            ("Wspólnota", wspolnota),
            ("Wykonawca", wykonawca),
            ("Data", _fmt_date(data)),
        ]
    )
    pdf.ln(4)

    # Lokale grouped per pion.
    pdf.set_font(FONT, "B", 11)
    pdf.cell(0, 7, "Płyty balkonowe", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    widths = (22.0, 38.0, 35.0, 40.0, 45.0)
    aligns = ("C", "L", "R", "R", "R")
    header = ("Pion", "Lokal", "m²", "Cena za m² netto (zł)", "Wartość netto (zł)")
    price = format_amount(koszt.cena_m2_netto)

    def slab_header() -> None:
        pdf.set_font(FONT, "B", 9)
        pdf.table_row(header, widths, ("C",) * 5, bold=True, fill=_HEADER_FILL)
        pdf.set_font(FONT, "", 9)

    pdf.on_new_page = slab_header
    slab_header()
    if not koszt.lokale:
        pdf.table_row(("–", "Brak lokali", "0,00", price, "0,00"), widths, aligns)
    for pion in koszt.piony:
        for lokal in (row for row in koszt.lokale if row.pion == pion.pion):
            pdf.table_row(
                (str(lokal.pion), lokal.label, _fmt_m2(lokal.m2), price, format_amount(lokal.netto)),
                widths,
                aligns,
            )
        pdf.table_row(
            ("", f"Razem pion {pion.pion}", _fmt_m2(pion.m2), "", format_amount(pion.netto)),
            widths,
            aligns,
            bold=True,
            fill=_SUBTOTAL_FILL,
        )
    pdf.table_row(
        ("", "Razem płyty", _fmt_m2(koszt.m2_razem), price, format_amount(koszt.netto_plyty)),
        widths,
        aligns,
        bold=True,
        fill=_HEADER_FILL,
    )
    pdf.on_new_page = None

    # Other positions.
    if koszt.pozycje:
        pdf.ln(5)
        pdf.set_font(FONT, "B", 11)
        pdf.cell(0, 7, "Pozostałe pozycje", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        p_widths = (62.0, 14.0, 24.0, 40.0, 40.0)
        p_aligns = ("L", "C", "R", "R", "R")
        p_header = ("Opis", "j.m.", "Ilość", "Cena jedn. netto (zł)", "Wartość netto (zł)")

        def positions_header() -> None:
            pdf.set_font(FONT, "B", 9)
            pdf.table_row(p_header, p_widths, ("C",) * 5, bold=True, fill=_HEADER_FILL)
            pdf.set_font(FONT, "", 9)

        pdf.on_new_page = positions_header
        positions_header()
        for position in koszt.pozycje:
            pdf.table_row(
                (
                    position.opis,
                    position.jm,
                    format_amount(position.ilosc),
                    format_amount(position.cena_jedn_netto),
                    format_amount(position.netto),
                ),
                p_widths,
                p_aligns,
            )
        pdf.table_row(
            ("Razem pozostałe pozycje", "", "", "", format_amount(koszt.netto_pozycji)),
            p_widths,
            p_aligns,
            bold=True,
            fill=_HEADER_FILL,
        )
        pdf.on_new_page = None

    # Totals.
    pdf.ln(5)
    totals: list[tuple[str, Decimal, bool]] = [("Płyty balkonowe netto", koszt.netto_plyty, False)]
    if koszt.pozycje:
        totals.append(("Pozostałe pozycje netto", koszt.netto_pozycji, False))
    totals += [
        ("Razem netto", koszt.netto, True),
        (f"VAT {_fmt_proc(koszt.stawka_vat)}%", koszt.vat, False),
        ("Razem brutto", koszt.brutto, True),
    ]
    t_widths = (60.0, 45.0)
    for label, amount, bold in totals:
        if pdf.will_page_break(7):
            pdf.add_page()
        pdf.set_x(pdf.w - pdf.r_margin - sum(t_widths))
        pdf.set_font(FONT, "B" if bold else "", 10)
        pdf.cell(t_widths[0], 7, label, border="B")
        pdf.cell(t_widths[1], 7, f"{format_amount(amount)} zł", border="B", align="R")
        pdf.ln(7)

    pdf.ln(3)
    pdf.set_font(FONT, "", 8)
    pdf.multi_cell(
        0,
        4.5,
        "Kwoty w wierszach zaokrąglono do grosza; sumy obliczono z wartości dokładnych. "
        "VAT liczony od kwoty netto.",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    return pdf.to_bytes()


# ---------------------------------------------------------------------------------------------- Ogłoszenie


def ogloszenie_pdf(
    tytul: str,
    tresc: str,
    *,
    wspolnota: str | None = None,
    data: date | None = None,
    podpis: str | None = None,
) -> bytes:
    """Stairwell notice: A4 portrait, large type. Blank lines in `tresc` separate paragraphs."""
    pdf = _Pdf(tytul)
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=22)
    pdf.set_margins(20, 20, 20)
    pdf.add_page()

    if wspolnota:
        pdf.set_font(FONT, "", 14)
        pdf.multi_cell(0, 7, wspolnota, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(6)

    pdf.set_font(FONT, "B", 30)
    pdf.multi_cell(0, 13, tytul, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(8)

    pdf.set_font(FONT, "", 18)
    paragraphs = [p.strip() for p in tresc.replace("\r\n", "\n").split("\n\n") if p.strip()]
    for paragraph in paragraphs:
        pdf.multi_cell(0, 9, paragraph, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(5)

    if data or podpis:
        pdf.ln(6)
        pdf.set_font(FONT, "", 16)
        if data:
            pdf.multi_cell(0, 8, _fmt_date(data), align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        if podpis:
            pdf.multi_cell(0, 8, podpis, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    return pdf.to_bytes()


# ---------------------------------------------------------------------------------------------- Rozdzielnik XLSX

_FMT_M2 = "0.00"
_FMT_PLN = "#,##0.00"
_FMT_PROC = "0.00%"
_XLSX_HEADERS = ("Lokal", "Właściciel", "m² przyjęte", "Udział %", "Kwota (PLN)")


def rozdzielnik_xlsx(
    wynik: RozdzielnikResult,
    *,
    obliczyl: str,
    zatwierdzil: str,
    data: date | datetime,
    numer: str | None = None,
) -> bytes:
    """The approved rozdzielnik for accounting: one sheet 'Rozdzielnik'. Refuses a self-approved one."""
    check_four_eyes(obliczyl, zatwierdzil)

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Rozdzielnik"
    bold = Font(bold=True)
    header_fill = PatternFill("solid", start_color="DDDDDD")

    ws.append(list(_XLSX_HEADERS))
    for cell in ws[1]:
        cell.font = bold
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"

    for row in wynik.rows:
        ws.append([row.label, row.wlasciciel, row.m2, row.udzial, row.kwota])
        r = ws.max_row
        ws.cell(r, 3).number_format = _FMT_M2
        ws.cell(r, 4).number_format = _FMT_PROC
        ws.cell(r, 5).number_format = _FMT_PLN

    def money_row(label: str, amount: Decimal, *, strong: bool = False) -> None:
        ws.append([label, None, None, None, amount])
        r = ws.max_row
        ws.cell(r, 5).number_format = _FMT_PLN
        if strong:
            ws.cell(r, 1).font = bold
            ws.cell(r, 5).font = bold

    ws.append(["Razem", None, wynik.m2_razem, None, wynik.suma])
    r = ws.max_row
    ws.cell(r, 3).number_format = _FMT_M2
    ws.cell(r, 5).number_format = _FMT_PLN
    for col in (1, 3, 5):
        ws.cell(r, col).font = bold
    money_row("Różnica zaokrągleń (fundusz remontowy)", wynik.roznica_fundusz)
    money_row("Do rozdzielenia", wynik.cel, strong=True)

    ws.append([])
    money_row("Koszt płyt brutto", wynik.koszt_brutto)
    ws.append(["Udział właścicieli", None, None, None, wynik.udzial_wlascicieli_proc / 100])
    ws.cell(ws.max_row, 5).number_format = _FMT_PROC
    if numer:
        ws.append(["Numer", numer])
    ws.append(["Obliczył", obliczyl])
    ws.append(["Zatwierdził", zatwierdzil])
    ws.append(["Data", data])
    ws.cell(ws.max_row, 2).number_format = (
        "DD.MM.YYYY HH:MM" if isinstance(data, datetime) else "DD.MM.YYYY"
    )
    ws.cell(ws.max_row, 2).alignment = Alignment(horizontal="left")

    ws.append([])
    ws.append([SYNTHETIC])
    ws.cell(ws.max_row, 1).font = Font(bold=True, italic=True, color="C00000")

    for col, width in enumerate((16, 34, 14, 12, 16), start=1):
        ws.column_dimensions[get_column_letter(col)].width = width

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
