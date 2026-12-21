"""Synthetic KSeF invoices (APP_SPEC 10): parse an XML shaped like the FA schema, match it to a contract.

The parser ignores namespaces, so FA(2), FA(3) and our synthetic files all read the same way.
Net and VAT are the sums over every rate bucket (P_13_1 = 23 %, P_13_2 = 8 %, P_13_3 = 5 %, ...),
so an 8 % invoice written correctly into P_13_2 / P_14_2 still gives its totals.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

TOLERANCE = Decimal("0.01")   # ±1 % of the contract's gross
GROSZ = Decimal("0.01")

_NET_TAG = re.compile(r"P_13_\d+(_\d+)?")   # net per rate bucket (P_13_6_1 ... in FA(3))
_VAT_TAG = re.compile(r"P_14_\d+")          # VAT per rate bucket; P_14_xW (VAT in PLN) is excluded


class InvoiceError(ValueError):
    """The XML is not an invoice this parser can read; the message is Polish."""


@dataclass(frozen=True)
class InvoiceLine:
    name: str                  # P_7
    unit: str                  # P_8A
    quantity: Decimal          # P_8B
    unit_net: Decimal | None   # P_9A
    net: Decimal               # P_11
    vat_rate: str              # P_12: "23", "8", "zw", ...


@dataclass(frozen=True)
class Invoice:
    number: str                # P_2
    issue_date: date           # P_1
    kind: str                  # RodzajFaktury: VAT or KOR
    seller_nip: str
    seller_name: str
    buyer_nip: str
    buyer_name: str
    currency: str
    net: Decimal               # sum of P_13_*
    vat: Decimal               # sum of P_14_*
    gross: Decimal             # P_15
    lines: list[InvoiceLine] = field(default_factory=list)
    corrected_number: str | None = None   # KOR only: DaneFaKorygowanej/NrFaKorygowanej

    def faktura_row(self) -> dict[str, Any]:
        """Columns of app.faktura; `linie` is JSON-ready (amounts as strings)."""
        return {
            "numer": self.number,
            "data": self.issue_date,
            "rodzaj": self.kind,
            "netto": self.net,
            "vat": self.vat,
            "brutto": self.gross,
            "linie": [
                {"opis": ln.name, "jm": ln.unit, "ilosc": str(ln.quantity),
                 "cena_jedn_netto": None if ln.unit_net is None else str(ln.unit_net),
                 "netto": str(ln.net), "stawka_vat": ln.vat_rate}
                for ln in self.lines
            ],
        }


@dataclass(frozen=True)
class ContractMatch:
    """Result of match_contract.

    `contract` is the same-NIP contract closest in gross amount (None when no contract has the
    seller's NIP); `matched` says whether it lies within ±1 %. `difference` = invoice gross minus
    contract gross; `difference_pct` relative to the contract's gross. `flags` are Polish notes on
    every mismatch, empty when everything agrees.
    """

    matched: bool
    contract: Mapping[str, Any] | None
    difference: Decimal | None
    difference_pct: Decimal | None
    flags: list[str]


# ---------------------------------------------------------------- parsing

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el: ET.Element | None, *path: str) -> ET.Element | None:
    """Follow a path of local names, ignoring namespaces."""
    for name in path:
        if el is None:
            return None
        el = next((c for c in el if _local(c.tag) == name), None)
    return el


def _text(el: ET.Element | None, *path: str) -> str:
    found = _child(el, *path)
    return (found.text or "").strip() if found is not None else ""


def _decimal(value: str, what: str) -> Decimal:
    try:
        return Decimal(value.replace(",", ".").replace(" ", ""))
    except InvalidOperation as e:
        raise InvoiceError(f"Faktura: nieprawidłowa kwota w polu {what}: „{value}”.") from e


def _nip(value: str) -> str:
    return re.sub(r"\D", "", value or "")


def parse_invoice(xml: bytes) -> Invoice:
    """Read a KSeF-shaped invoice. Raises InvoiceError with a Polish message on bad input."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise InvoiceError(f"Plik nie jest poprawnym XML: {e}.") from e
    if _local(root.tag) != "Faktura":
        raise InvoiceError("To nie jest faktura w układzie KSeF (brak elementu Faktura).")
    fa = _child(root, "Fa")
    if fa is None:
        raise InvoiceError("Faktura nie ma sekcji Fa.")

    number, issued = _text(fa, "P_2"), _text(fa, "P_1")
    if not number or not issued:
        raise InvoiceError("Faktura nie ma numeru (P_2) albo daty wystawienia (P_1).")
    try:
        issue_date = date.fromisoformat(issued)
    except ValueError as e:
        raise InvoiceError(f"Faktura: nieprawidłowa data P_1: „{issued}”.") from e

    net = vat = Decimal("0")
    gross: Decimal | None = None
    lines: list[InvoiceLine] = []
    for el in fa:
        tag, value = _local(el.tag), (el.text or "").strip()
        if _NET_TAG.fullmatch(tag) and value:
            net += _decimal(value, tag)
        elif _VAT_TAG.fullmatch(tag) and value:
            vat += _decimal(value, tag)
        elif tag == "P_15" and value:
            gross = _decimal(value, tag)
        elif tag == "FaWiersz":
            unit_net = _text(el, "P_9A")
            lines.append(InvoiceLine(
                name=_text(el, "P_7"),
                unit=_text(el, "P_8A"),
                quantity=_decimal(_text(el, "P_8B") or "1", "P_8B"),
                unit_net=_decimal(unit_net, "P_9A") if unit_net else None,
                net=_decimal(_text(el, "P_11") or "0", "P_11"),
                vat_rate=_text(el, "P_12"),
            ))
    if gross is None:
        raise InvoiceError("Faktura nie ma kwoty brutto (P_15).")

    kind = _text(fa, "RodzajFaktury") or "VAT"
    return Invoice(
        number=number,
        issue_date=issue_date,
        kind=kind,
        seller_nip=_nip(_text(root, "Podmiot1", "DaneIdentyfikacyjne", "NIP")),
        seller_name=_text(root, "Podmiot1", "DaneIdentyfikacyjne", "Nazwa"),
        buyer_nip=_nip(_text(root, "Podmiot2", "DaneIdentyfikacyjne", "NIP")),
        buyer_name=_text(root, "Podmiot2", "DaneIdentyfikacyjne", "Nazwa"),
        currency=_text(fa, "KodWaluty") or "PLN",
        net=net,
        vat=vat,
        gross=gross,
        lines=lines,
        corrected_number=_text(fa, "DaneFaKorygowanej", "NrFaKorygowanej") or None,
    )


# ---------------------------------------------------------------- matching

def _contract_gross(contract: Mapping[str, Any]) -> Decimal | None:
    """`brutto` if given, else `wartosc_netto` × (1 + `stawka_vat`); the rate as 8 / 23 or 0.08 / 0.23."""
    if contract.get("brutto") is not None:
        return Decimal(str(contract["brutto"]))
    if contract.get("wartosc_netto") is None:
        return None
    net = Decimal(str(contract["wartosc_netto"]))
    rate = Decimal(str(contract.get("stawka_vat") or 0))
    if rate >= 1:
        rate /= 100
    return (net * (1 + rate)).quantize(GROSZ, rounding=ROUND_HALF_UP)


def _pl(amount: Decimal) -> str:
    """1234567.8 -> '1 234 567,80 zł'."""
    q = amount.quantize(GROSZ, rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    whole, _, frac = f"{abs(q):.2f}".partition(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return f"{sign}{' '.join(groups)},{frac} zł"


def _self_check(invoice: Invoice) -> list[str]:
    """The invoice's own arithmetic."""
    flags: list[str] = []
    if invoice.lines:
        lines_net = sum((ln.net for ln in invoice.lines), Decimal("0"))
        if lines_net != invoice.net:
            flags.append(f"Suma pozycji netto ({_pl(lines_net)}) różni się od sumy netto faktury "
                         f"({_pl(invoice.net)}).")
    if invoice.net + invoice.vat != invoice.gross:
        flags.append(f"Netto + VAT ({_pl(invoice.net + invoice.vat)}) nie równa się kwocie brutto "
                     f"({_pl(invoice.gross)}).")
    if invoice.kind == "KOR":
        nr = f" do faktury {invoice.corrected_number}" if invoice.corrected_number else ""
        flags.append(f"Faktura korygująca{nr}: sprawdź korektę ręcznie.")
    if invoice.currency != "PLN":
        flags.append(f"Waluta faktury to {invoice.currency}, nie PLN.")
    return flags


def match_contract(invoice: Invoice, contracts: Iterable[Mapping[str, Any]]) -> ContractMatch:
    """Match by seller NIP and gross amount within ±1 % of the contract's gross.

    Each contract is a mapping with `nip` (the contractor's NIP) and either `brutto` or
    `wartosc_netto` + `stawka_vat` (app.umowa joined with crm.kontrahent). Optional:
    `nip_nabywcy` (the wspólnota's NIP), checked against the invoice's buyer, and `numer`.
    """
    flags = _self_check(invoice)
    same_nip = [c for c in contracts if _nip(str(c.get("nip") or "")) == invoice.seller_nip]
    if not same_nip:
        flags.insert(0, f"Brak umowy z wystawcą faktury (NIP {invoice.seller_nip or 'brak'}).")
        return ContractMatch(False, None, None, None, flags)

    priced = [(c, g) for c in same_nip if (g := _contract_gross(c)) is not None and g > 0]
    if not priced:
        flags.insert(0, "Umowa z tym wykonawcą nie ma wartości: nie można porównać kwot.")
        return ContractMatch(False, same_nip[0], None, None, flags)

    contract, gross = min(priced, key=lambda cg: abs(invoice.gross - cg[1]))
    difference = invoice.gross - gross
    pct = (difference / gross * 100).quantize(GROSZ, rounding=ROUND_HALF_UP)
    matched = abs(difference) <= gross * TOLERANCE
    numer = f" {contract['numer']}" if contract.get("numer") else ""
    if not matched:
        flags.insert(0, f"Kwota brutto faktury ({_pl(invoice.gross)}) różni się od umowy{numer} "
                        f"({_pl(gross)}) o {_pl(difference)} ({pct}%), poza tolerancją ±1%.")
    buyer = _nip(str(contract.get("nip_nabywcy") or ""))
    if buyer and buyer != invoice.buyer_nip:
        flags.append(f"NIP nabywcy na fakturze ({invoice.buyer_nip or 'brak'}) nie zgadza się "
                     f"z NIP wspólnoty ({buyer}).")
    return ContractMatch(matched, contract, difference, pct, flags)
