"""app.docs_out: the annex and notice PDFs, and the rozdzielnik XLSX."""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from openpyxl import load_workbook

from app import docs_out
from app.docs_out import ogloszenie_pdf, rozdzielnik_xlsx, zalacznik_nr1_pdf
from app.money import (
    FourEyesError,
    LokalArea,
    OtherPosition,
    RozdzielnikLokal,
    RozdzielnikResult,
    compute_cost,
    compute_rozdzielnik,
)

D = Decimal
POLISH = "Zażółć gęślą jaźń – ĄĆĘŁŃÓŚŹŻ ąćęłńóśźż"


def page_count(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf))


@pytest.fixture
def cost():  # type: ignore[no-untyped-def]
    lokale = [LokalArea(i, 3 + i % 3, D("4.37") + D(i) / 100, f"{i}", "Właściciel") for i in range(1, 16)]
    pozycje = [
        OtherPosition("Rusztowanie elewacyjne z montażem i demontażem", "kpl", D("1"), D("2500.00")),
        OtherPosition("Obróbki blacharskie – źródło: oferta", "mb", D("12.50"), D("45.99")),
    ]
    return compute_cost(lokale, D("123.45"), pozycje, stawka_vat=D("8"))


@pytest.fixture
def rozdzielnik() -> RozdzielnikResult:
    lokale = [
        RozdzielnikLokal(101, D("4.44"), "1", "Anna Testowa"),
        RozdzielnikLokal(102, D("3.33"), "2", "Jan Przykładowy"),
        RozdzielnikLokal(103, D("5.55"), "3", "Zofia Wymyślona"),
    ]
    return compute_rozdzielnik(D("7777.77"), lokale, D("85"))


@pytest.fixture
def footer_texts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every text written with cell(), to check the footer without decoding the PDF."""
    seen: list[str] = []
    original = docs_out._Pdf.cell

    def recording_cell(self: docs_out._Pdf, *args: Any, **kwargs: Any) -> bool:
        text = kwargs.get("text", args[2] if len(args) > 2 else "")
        seen.append(text)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(docs_out._Pdf, "cell", recording_cell)
    return seen


# ---------------------------------------------------------------------------------------------- Załącznik nr 1


def test_zalacznik_is_a_pdf_with_polish_text(cost) -> None:  # type: ignore[no-untyped-def]
    pdf = zalacznik_nr1_pdf(
        cost,
        projekt=f"Remont balkonów – piony 3–5 ({POLISH})",
        wspolnota="Wspólnota Mieszkaniowa Źródlana 7",
        wykonawca="Bud-Łęk Sp. z o.o.",
        data=date(2026, 12, 21),
        umowa_nr="U/1/2026",
    )
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 5_000
    assert page_count(pdf) == 1


def test_zalacznik_long_table_breaks_pages_with_footer_on_each(footer_texts: list[str]) -> None:
    lokale = [LokalArea(i, 1 + i % 6, D("5.12"), f"{i}") for i in range(1, 121)]
    cost = compute_cost(lokale, D("410.00"))
    pdf = zalacznik_nr1_pdf(cost, projekt="Ż", wspolnota="Ś", wykonawca="Ł", data=date(2026, 12, 21))
    pages = page_count(pdf)
    assert pages > 1
    assert footer_texts.count("Dane syntetyczne") == pages


def test_zalacznik_without_lokale_or_positions_still_renders() -> None:
    cost = compute_cost([], D("100.00"))
    pdf = zalacznik_nr1_pdf(cost, projekt="P", wspolnota="W", wykonawca="X", data=date(2026, 1, 2))
    assert pdf.startswith(b"%PDF")


# ---------------------------------------------------------------------------------------------- Ogłoszenie


def test_ogloszenie_is_a_pdf_with_polish_text(footer_texts: list[str]) -> None:
    pdf = ogloszenie_pdf(
        "Remont balkonów – udostępnienie lokali",
        f"Szanowni Państwo,\n\nprosimy o udostępnienie balkonów od 12.01.2027.\n\n{POLISH}",
        wspolnota="Wspólnota Mieszkaniowa Źródlana 7",
        data=date(2026, 12, 21),
        podpis="Administrator",
    )
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 5_000
    assert "Dane syntetyczne" in footer_texts


def test_ogloszenie_long_text_flows_onto_more_pages() -> None:
    tresc = "\n\n".join(f"Akapit {i}: {POLISH}." for i in range(40))
    pdf = ogloszenie_pdf("Ogłoszenie", tresc)
    assert page_count(pdf) > 1


# ---------------------------------------------------------------------------------------------- Rozdzielnik XLSX


def load(data: bytes):  # type: ignore[no-untyped-def]
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Rozdzielnik"]
    return wb["Rozdzielnik"]


def find_row(ws, label: str) -> int:  # type: ignore[no-untyped-def]
    for row in range(1, ws.max_row + 1):
        if ws.cell(row, 1).value == label:
            return row
    raise AssertionError(f"no row {label!r}")


def test_rozdzielnik_xlsx_headers_values_and_totals(rozdzielnik: RozdzielnikResult) -> None:
    data = rozdzielnik_xlsx(
        rozdzielnik, obliczyl="Bolek", zatwierdzil="Lolek", data=date(2026, 12, 21), numer="R/2026/01"
    )
    ws = load(data)
    assert [c.value for c in ws[1]] == ["Lokal", "Właściciel", "m² przyjęte", "Udział %", "Kwota (PLN)"]
    assert all(c.font.bold for c in ws[1])

    assert [ws.cell(2, col).value for col in (1, 2)] == ["1", "Anna Testowa"]
    assert ws.cell(2, 3).data_type == "n"  # Decimal written as a number, not text
    assert D(str(ws.cell(2, 3).value)) == D("4.44")
    assert D(str(ws.cell(2, 4).value)) == D("0.333333")
    assert D(str(ws.cell(2, 5).value)) == D("2203.70")
    assert ws.cell(3, 2).value == "Jan Przykładowy"
    assert (ws.cell(2, 3).number_format, ws.cell(2, 4).number_format, ws.cell(2, 5).number_format) == (
        "0.00",
        "0.00%",
        "#,##0.00",
    )

    kwoty = [D(str(ws.cell(r, 5).value)) for r in (2, 3, 4)]
    razem = find_row(ws, "Razem")
    roznica = find_row(ws, "Różnica zaokrągleń (fundusz remontowy)")
    cel = find_row(ws, "Do rozdzielenia")
    assert razem == 5
    assert D(str(ws.cell(razem, 5).value)) == D("6611.11") == sum(kwoty)
    assert D(str(ws.cell(razem, 3).value)) == D("13.32")
    assert D(str(ws.cell(roznica, 5).value)) == D("-0.01")
    assert D(str(ws.cell(cel, 5).value)) == D("6611.10")
    assert sum(kwoty) + D(str(ws.cell(roznica, 5).value)) == D(str(ws.cell(cel, 5).value))
    assert ws.cell(razem, 5).number_format == "#,##0.00"

    assert D(str(ws.cell(find_row(ws, "Udział właścicieli"), 5).value)) == D("0.85")
    assert ws.cell(find_row(ws, "Numer"), 2).value == "R/2026/01"
    assert ws.cell(find_row(ws, "Obliczył"), 2).value == "Bolek"
    assert ws.cell(find_row(ws, "Zatwierdził"), 2).value == "Lolek"
    data_cell = ws.cell(find_row(ws, "Data"), 2)
    assert data_cell.value == datetime(2026, 12, 21)
    assert data_cell.number_format == "DD.MM.YYYY"
    assert find_row(ws, "Dane syntetyczne") > find_row(ws, "Data")
    assert ws.column_dimensions["B"].width >= 30


def test_rozdzielnik_xlsx_refuses_self_approval(rozdzielnik: RozdzielnikResult) -> None:
    with pytest.raises(FourEyesError, match="Zatwierdzić musi inna osoba niż ta, która liczyła."):
        rozdzielnik_xlsx(rozdzielnik, obliczyl="Bolek", zatwierdzil="bolek", data=date(2026, 12, 21))


def test_rozdzielnik_xlsx_accepts_a_timestamp(rozdzielnik: RozdzielnikResult) -> None:
    ws = load(rozdzielnik_xlsx(rozdzielnik, obliczyl="a", zatwierdzil="b", data=datetime(2026, 12, 21, 9, 30)))
    cell = ws.cell(find_row(ws, "Data"), 2)
    assert cell.value == datetime(2026, 12, 21, 9, 30)
    assert cell.number_format == "DD.MM.YYYY HH:MM"
