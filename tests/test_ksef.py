"""app.ksef: parse the generated KSeF-shaped invoices and match them to contracts within ±1 %."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest

from app import ksef
from demo.make_documents import documents_data, make_documents


def plus(tag: str) -> str:
    return f"remonty.demo+{tag}@gmail.com"


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any]]:
    out = tmp_path_factory.mktemp("dokumenty")
    return out, make_documents(out, plus_address=plus)


@pytest.fixture(scope="module")
def data() -> dict[str, Any]:
    return documents_data(plus)


def _invoices(generated: tuple[Path, dict[str, Any]]) -> list[tuple[ksef.Invoice, dict[str, Any]]]:
    out, manifest = generated
    return [(ksef.parse_invoice((out / f["file"]).read_bytes()), f)
            for f in manifest["files"] if f["kind"] == "faktura"]


def test_generated_invoices_parse_with_manifest_figures(generated: tuple[Path, dict[str, Any]],
                                                        data: dict[str, Any]) -> None:
    invoices = _invoices(generated)
    assert len(invoices) == 2
    buyer_nip = data["settlement_project"]["addressee"]["nip"]
    for inv, entry in invoices:
        assert inv.number == entry["number"]
        assert inv.issue_date == date.fromisoformat(entry["date"])
        assert inv.kind == "VAT"
        assert inv.seller_nip == entry["nip"]
        assert inv.buyer_nip == buyer_nip
        assert inv.currency == "PLN"
        assert (inv.net, inv.vat, inv.gross) == (Decimal(entry["net"]), Decimal(entry["vat"]),
                                                 Decimal(entry["gross"]))
        assert sum(ln.net for ln in inv.lines) == inv.net
        assert inv.net + inv.vat == inv.gross
        assert all(isinstance(ln.quantity, Decimal) for ln in inv.lines)


def test_slab_invoice_quantities_come_from_the_register(generated: tuple[Path, dict[str, Any]],
                                                        data: dict[str, Any]) -> None:
    [(inv, _entry)] = [(i, e) for i, e in _invoices(generated) if e["kontrahent_id"] == 4]
    register = data["settlement_project"]["m2_by_pion"]
    assert [ln.quantity for ln in inv.lines] == [register[1], register[2]]
    assert {ln.unit for ln in inv.lines} == {"m²"}
    assert {ln.vat_rate for ln in inv.lines} == {"8"}
    assert {ln.unit_net for ln in inv.lines} == {Decimal("650.00")}
    assert inv.vat == (inv.net * Decimal("0.08")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def test_generated_invoices_match_their_seeded_contracts(generated: tuple[Path, dict[str, Any]],
                                                         data: dict[str, Any]) -> None:
    for inv, entry in _invoices(generated):
        result = ksef.match_contract(inv, data["contracts"])
        assert result.matched, result.flags
        assert result.contract is not None and result.contract["for_invoice"] == entry["file"]
        assert result.difference == Decimal("0")
        assert result.flags == []


def test_faktura_row_has_the_app_faktura_columns(generated: tuple[Path, dict[str, Any]]) -> None:
    inv, _entry = _invoices(generated)[0]
    row = inv.faktura_row()
    assert set(row) == {"numer", "data", "rodzaj", "netto", "vat", "brutto", "linie"}
    assert all(isinstance(v, str) for ln in row["linie"] for k, v in ln.items() if k in ("ilosc", "netto"))


# ---------------------------------------------------------------- ±1 %

SELLER = "3992959663"
BUYER = "9386379401"


def _xml(gross: str = "1080.00", net: str = "1000.00", vat: str = "80.00", line_net: str | None = None,
         kind: str = "VAT", ns: str = "http://crd.gov.pl/wzor/2023/06/29/12648/", extra: str = "") -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Faktura xmlns="{ns}">
  <Podmiot1><DaneIdentyfikacyjne><NIP>{SELLER}</NIP><Nazwa>BetonTech Sp. z o.o.</Nazwa></DaneIdentyfikacyjne></Podmiot1>
  <Podmiot2><DaneIdentyfikacyjne><NIP>{BUYER}</NIP><Nazwa>Wspólnota</Nazwa></DaneIdentyfikacyjne></Podmiot2>
  <Fa>
    <KodWaluty>PLN</KodWaluty><P_1>2027-04-30</P_1><P_2>FV/1/2027</P_2>
    <P_13_2>{net}</P_13_2><P_14_2>{vat}</P_14_2><P_15>{gross}</P_15>
    <RodzajFaktury>{kind}</RodzajFaktury>{extra}
    <FaWiersz><NrWierszaFa>1</NrWierszaFa><P_7>Remont płyty</P_7><P_8A>m²</P_8A><P_8B>2</P_8B>
      <P_9A>500.00</P_9A><P_11>{line_net or net}</P_11><P_12>8</P_12></FaWiersz>
  </Fa>
</Faktura>""".encode()


def _contract(brutto: str, **more: Any) -> dict[str, Any]:
    return {"id": 1, "numer": "UM/1", "nip": SELLER, "brutto": Decimal(brutto), **more}


@pytest.mark.parametrize("contract_gross, matched", [
    ("1080.00", True),
    ("1069.31", True),     # invoice +1.00 %: inside
    ("1090.80", True),     # invoice -0.99 %
    ("1060.00", False),    # invoice +1.89 %
    ("1100.00", False),    # invoice -1.82 %
])
def test_match_within_one_percent_of_the_contract(contract_gross: str, matched: bool) -> None:
    result = ksef.match_contract(ksef.parse_invoice(_xml()), [_contract(contract_gross)])
    assert result.matched is matched
    assert result.difference == Decimal("1080.00") - Decimal(contract_gross)
    assert result.contract is not None
    assert any("poza tolerancją ±1%" in f for f in result.flags) is (not matched)


def test_match_computes_gross_from_net_and_rate_in_either_form() -> None:
    inv = ksef.parse_invoice(_xml())
    for rate in (8, "8.00", Decimal("0.08")):
        contract = {"nip": SELLER, "wartosc_netto": Decimal("1000.00"), "stawka_vat": rate}
        assert ksef.match_contract(inv, [contract]).difference == Decimal("0")


def test_match_picks_the_closest_contract_of_the_seller() -> None:
    contracts = [_contract("5000.00", id=1), _contract("1081.00", id=2),
                 {"id": 3, "nip": "1111111111", "brutto": Decimal("1080.00")}]
    result = ksef.match_contract(ksef.parse_invoice(_xml()), contracts)
    assert result.matched and result.contract is not None and result.contract["id"] == 2


def test_no_contract_with_the_sellers_nip() -> None:
    result = ksef.match_contract(ksef.parse_invoice(_xml()), [{"nip": "1111111111", "brutto": "1080.00"}])
    assert not result.matched and result.contract is None and result.difference is None
    assert result.flags[0].startswith("Brak umowy z wystawcą faktury")


def test_buyer_nip_mismatch_is_flagged() -> None:
    result = ksef.match_contract(ksef.parse_invoice(_xml()), [_contract("1080.00", nip_nabywcy="2043321812")])
    assert result.matched
    assert any("NIP nabywcy" in f for f in result.flags)


def test_invoice_arithmetic_is_checked() -> None:
    result = ksef.match_contract(ksef.parse_invoice(_xml(line_net="990.00", gross="1081.00")),
                                 [_contract("1081.00")])
    assert any("Suma pozycji netto" in f for f in result.flags)
    assert any("nie równa się kwocie brutto" in f for f in result.flags)


def test_correction_invoice_is_read_and_flagged() -> None:
    extra = "<DaneFaKorygowanej><NrFaKorygowanej>FV/0/2027</NrFaKorygowanej></DaneFaKorygowanej>"
    inv = ksef.parse_invoice(_xml(kind="KOR", ns="urn:any", extra=extra))
    assert inv.kind == "KOR" and inv.corrected_number == "FV/0/2027"
    flags = ksef.match_contract(inv, [_contract("1080.00")]).flags
    assert any("Faktura korygująca do faktury FV/0/2027" in f for f in flags)


def test_parser_ignores_namespaces_and_sums_rate_buckets() -> None:
    xml = _xml(gross="1353.00", net="1000.00", vat="80.00", line_net="1230.00",
               ns="", extra="").replace(b' xmlns=""', b"")
    xml = xml.replace(b"<P_15>", b"<P_13_1>230.00</P_13_1><P_14_1>52.90</P_14_1><P_14_1W>52.90</P_14_1W><P_15>")
    inv = ksef.parse_invoice(xml)
    assert (inv.net, inv.vat) == (Decimal("1230.00"), Decimal("132.90"))   # P_14_1W is not counted


@pytest.mark.parametrize("bad, message", [
    (b"<nie-xml", "poprawnym XML"),
    (b"<Zamowienie/>", "Faktura"),
    (b"<Faktura><Fa><P_2>1</P_2></Fa></Faktura>", "P_1"),
    (b"<Faktura><Fa><P_1>2027-01-01</P_1><P_2>1</P_2></Fa></Faktura>", "P_15"),
])
def test_bad_input_raises_a_polish_error(bad: bytes, message: str) -> None:
    with pytest.raises(ksef.InvoiceError, match=message):
        ksef.parse_invoice(bad)
