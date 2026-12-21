"""demo.make_documents: deterministic files, figures from the register, one off-register pion."""

from __future__ import annotations

import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest

from app import mail
from db.crm_data import build_crm
from demo.inject_offers import build_offer_email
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


def _by_kontrahent(data: dict[str, Any], kid: int) -> dict[str, Any]:
    return next(d for d in data["documents"] if d["kontrahent_id"] == kid)


def test_output_is_deterministic(generated: tuple[Path, dict[str, Any]], tmp_path: Path) -> None:
    first_dir, first = generated
    second = make_documents(tmp_path, plus_address=plus)
    assert second == first
    for f in first["files"]:
        assert (tmp_path / f["file"]).read_bytes() == (first_dir / f["file"]).read_bytes()
    assert (tmp_path / "manifest.json").read_bytes() == (first_dir / "manifest.json").read_bytes()


def test_manifest_lists_every_document(generated: tuple[Path, dict[str, Any]]) -> None:
    out, manifest = generated
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8")) == manifest
    kinds = [(f["kind"], f["kontrahent_id"]) for f in manifest["files"]]
    assert kinds == [("oferta_wykonawca", 1), ("oferta_wykonawca", 2), ("oferta_wykonawca", 3),
                     ("oferta_inspektor", 6), ("oferta_inspektor", 7), ("faktura", 4), ("faktura", 8)]
    tags = {1: "wykonawca1", 2: "wykonawca2", 3: "wykonawca3", 4: "wykonawca4",
            6: "inspektor1", 7: "inspektor2", 8: "inspektor3"}
    for f in manifest["files"]:
        assert f["sender_email"] == plus(tags[f["kontrahent_id"]])
        assert (out / f["file"]).stat().st_size == f["size"]
    assert {Path(f["file"]).suffix for f in manifest["files"] if f["kind"] == "faktura"} == {".xml"}


def test_pdfs_are_pdfs(generated: tuple[Path, dict[str, Any]]) -> None:
    out, manifest = generated
    pdfs = [f for f in manifest["files"] if f["file"].endswith(".pdf")]
    assert len(pdfs) == 5
    for f in pdfs:
        content = (out / f["file"]).read_bytes()
        assert content.startswith(b"%PDF")
        assert b"/Count 1" in content   # one page each, footer "Dane syntetyczne" on it


def test_xml_invoices_are_marked_synthetic(generated: tuple[Path, dict[str, Any]]) -> None:
    out, manifest = generated
    for f in manifest["files"]:
        if f["kind"] == "faktura":
            assert "Dane syntetyczne" in (out / f["file"]).read_text(encoding="utf-8")


def test_register_figures_come_from_the_crm(data: dict[str, Any]) -> None:
    crm = build_crm(plus)
    klatki = {k[0] for k in crm["klatka"] if k[1] == 1}
    expected = {p: sum((r[10] for r in crm["lokal"] if r[1] in klatki and r[5] == p and 1 <= r[4] <= 5),
                       Decimal("0")) for p in (3, 4, 5)}
    demo = data["demo_project"]
    assert demo["m2_by_pion"] == expected
    assert len(demo["lokale"]) == 15
    assert len(data["settlement_project"]["lokale"]) == 14
    assert data["settlement_project"]["addressee"]["kod"] == "WM-GRA"


def test_only_contractor_2_differs_from_the_register_on_pion_4(data: dict[str, Any]) -> None:
    register = data["demo_project"]["m2_by_pion"]
    for kid in (1, 3):
        offer = _by_kontrahent(data, kid)
        assert offer["m2_by_pion"] == register
        assert offer["m2_differs_from_register"] == {}
    offer2 = _by_kontrahent(data, 2)
    assert offer2["m2_differs_from_register"] == {4: Decimal("1.20")}
    assert offer2["m2_by_pion"][4] == register[4] + Decimal("1.20")
    slab_pion_4 = next(p for p in offer2["positions"] if p["pion"] == 4 and p["jm"] == "m²")
    assert slab_pion_4["ilosc"] == register[4] + Decimal("1.20")


def test_offer_totals_are_exact_and_there_is_one_cheapest_per_m2(data: dict[str, Any]) -> None:
    offers = [d for d in data["documents"] if d["kind"] == "oferta_wykonawca"]
    for o in offers:
        assert o["net"] == sum(p["wartosc_netto"] for p in o["positions"])
        assert o["vat"] == (o["net"] * Decimal("0.08")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        assert o["gross"] == o["net"] + o["vat"]
        assert {p["pion"] for p in o["positions"]} - {None} == {3, 4, 5}
        assert all(isinstance(p["ilosc"], Decimal) for p in o["positions"])
    prices = sorted(o["price_per_m2"] for o in offers)
    assert prices[0] < prices[1] < prices[2]
    assert min(offers, key=lambda o: o["price_per_m2"])["kontrahent_id"] == 2
    for o in (d for d in data["documents"] if d["kind"] == "oferta_inspektor"):
        assert o["vat"] == (o["net"] * Decimal("0.23")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def test_contracts_to_seed_match_the_invoices(data: dict[str, Any]) -> None:
    invoices = {d["file"]: d for d in data["documents"] if d["kind"] == "faktura"}
    assert len(data["contracts"]) == 2
    for c in data["contracts"]:
        inv = invoices[c["for_invoice"]]
        assert (c["kontrahent_id"], c["nip"]) == (inv["kontrahent_id"], inv["nip"])
        assert c["brutto"] == inv["gross"] and c["wartosc_netto"] == inv["net"]


def test_injected_offer_email_parses_back(generated: tuple[Path, dict[str, Any]]) -> None:
    out, manifest = generated
    entry = next(f for f in manifest["files"] if f["kontrahent_id"] == 2)
    pdf = (out / entry["file"]).read_bytes()
    msg = build_offer_email(entry, pdf, "remonty.demo@gmail.com", "Ewa Testowa", "+48 500 000 000")
    parsed = mail.parse_message(msg.as_bytes())
    assert parsed.sender_address == entry["sender_email"]
    assert parsed.subject == entry["subject"] and "Lipowa 14" in parsed.subject
    assert parsed.attachments == [(entry["file"], "application/pdf", pdf)]
    assert "Dane syntetyczne" in parsed.body
    other = build_offer_email(entry, pdf, "remonty.demo@gmail.com")
    assert other["Message-ID"] != msg["Message-ID"]
