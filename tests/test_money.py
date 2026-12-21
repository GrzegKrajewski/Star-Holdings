"""app.money: cost, discrepancies, rozdzielnik and four eyes. Golden values are computed by hand in comments."""

from __future__ import annotations

import dataclasses
import random
from decimal import Decimal

import pytest

from app.money import (
    FOUR_EYES_MESSAGE,
    FourEyesError,
    LokalArea,
    MoneyError,
    OtherPosition,
    RozdzielnikLokal,
    area_by_pion,
    check_four_eyes,
    compute_cost,
    compute_rozdzielnik,
    find_discrepancies,
    format_amount,
    round_grosze,
    to_decimal,
)

D = Decimal


def assert_no_floats(obj: object) -> None:
    """Walk dataclasses, tuples, lists and dicts; every number must be Decimal (ints only as ids/counts)."""
    if isinstance(obj, float):
        raise AssertionError(f"float found: {obj!r}")
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        for field in dataclasses.fields(obj):
            assert_no_floats(getattr(obj, field.name))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            assert_no_floats(item)
    elif isinstance(obj, dict):
        for key, value in obj.items():
            assert_no_floats(key)
            assert_no_floats(value)


# ---------------------------------------------------------------------------------------------- helpers


def test_to_decimal_refuses_floats_and_bools() -> None:
    with pytest.raises(TypeError):
        to_decimal(1.01)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        to_decimal(True)  # type: ignore[arg-type]
    assert to_decimal("1.01") == D("1.01")
    assert to_decimal(3) == D(3)
    with pytest.raises(MoneyError):
        to_decimal("abc")
    with pytest.raises(MoneyError):
        to_decimal(D("NaN"))


def test_round_grosze_is_half_up_not_bankers() -> None:
    assert round_grosze(D("0.005")) == D("0.01")  # ROUND_HALF_EVEN would give 0.00
    assert round_grosze(D("0.015")) == D("0.02")
    assert round_grosze(D("0.0049999")) == D("0.00")
    assert round_grosze(D("-0.005")) == D("-0.01")


def test_format_amount_polish() -> None:
    nbsp = "\u00a0"
    assert format_amount(D("1234567.891")) == f"1{nbsp}234{nbsp}567,89"
    assert format_amount(D("0.005")) == "0,01"
    assert format_amount(D("-1500")) == f"-1{nbsp}500,00"


# ---------------------------------------------------------------------------------------------- cost


def golden_cost():  # type: ignore[no-untyped-def]
    lokale = [
        LokalArea(11, 4, D("1.01"), "3"),  # deliberately out of pion order
        LokalArea(12, 3, D("1.01"), "1"),
        LokalArea(13, 3, D("1.01"), "2"),
    ]
    pozycje = [
        OtherPosition("Rusztowanie", "kpl", D("1"), D("2500.00")),
        OtherPosition("Obróbki blacharskie", "mb", D("12.50"), D("45.99")),
    ]
    return compute_cost(lokale, D("123.45"), pozycje, stawka_vat=D("8"))


def test_cost_golden_example() -> None:
    cost = golden_cost()
    # Each lokal: 1.01 × 123.45 = 124.6845 exactly -> displayed 124.68.
    assert [row.netto_dokladne for row in cost.lokale] == [D("124.6845")] * 3
    assert [row.netto for row in cost.lokale] == [D("124.68")] * 3
    # Pion 3: 2 × 124.6845 = 249.3690 -> 249.37 (not 2 × 124.68 = 249.36). Pion 4: 124.68.
    assert [(p.pion, p.liczba_lokali, p.m2, p.netto) for p in cost.piony] == [
        (3, 2, D("2.02"), D("249.37")),
        (4, 1, D("1.01"), D("124.68")),
    ]
    # Slab: 3 × 124.6845 = 374.0535 -> 374.05.
    assert cost.m2_razem == D("3.03")
    assert cost.netto_plyty == D("374.05")
    # Other positions: 2500.00 and 12.50 × 45.99 = 574.875 -> 574.88; together 3074.875 -> 3074.88.
    assert [p.netto for p in cost.pozycje] == [D("2500.00"), D("574.88")]
    assert cost.netto_pozycji == D("3074.88")
    # Netto: 374.0535 + 3074.875 = 3448.9285 -> 3448.93. VAT 8 %: 3448.93 × 0.08 = 275.9144 -> 275.91.
    assert cost.netto_dokladne == D("3448.9285")
    assert cost.netto == D("3448.93")
    assert cost.vat == D("275.91")
    assert cost.brutto == D("3724.84")
    assert_no_floats(cost)


def test_cost_total_is_rounded_from_exact_values_not_from_rounded_rows() -> None:
    # The documented rule: rows are rounded for display, totals come from exact values.
    cost = golden_cost()
    displayed_rows = sum((row.netto for row in cost.lokale), D(0))
    assert displayed_rows == D("374.04")
    assert cost.netto_plyty == D("374.05")


def test_cost_vat_and_gross_always_add_up() -> None:
    cost = compute_cost([LokalArea(1, 1, D("7.77"))], D("333.33"), stawka_vat=D("23"))
    # 7.77 × 333.33 = 2589.9741 -> 2589.97; VAT 23 %: 595.6931 -> 595.69; brutto 3185.66.
    assert (cost.netto, cost.vat, cost.brutto) == (D("2589.97"), D("595.69"), D("3185.66"))
    assert cost.netto + cost.vat == cost.brutto


def test_cost_half_up_at_the_end() -> None:
    cost = compute_cost([LokalArea(1, 1, D("0.50"))], D("0.01"), stawka_vat=D("0"))
    assert cost.netto_dokladne == D("0.0050")
    assert cost.netto == D("0.01")
    assert cost.vat == D("0.00")


def test_cost_default_vat_is_8_percent_and_accepts_str_and_int() -> None:
    cost = compute_cost([LokalArea(1, 2, "10.00")], 100)
    assert cost.stawka_vat == D("8")
    assert (cost.netto, cost.vat, cost.brutto) == (D("1000.00"), D("80.00"), D("1080.00"))
    assert isinstance(cost.lokale[0].m2, Decimal)


def test_cost_without_lokale_counts_only_other_positions() -> None:
    cost = compute_cost([], D("100.00"), [OtherPosition("Kontener", "szt.", 2, "450.50")])
    assert cost.piony == ()
    assert cost.netto_plyty == D("0.00")
    assert cost.netto == D("901.00")


def test_cost_refuses_floats() -> None:
    with pytest.raises(TypeError):
        LokalArea(1, 1, 1.01)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        OtherPosition("x", "szt.", D(1), 9.99)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        compute_cost([LokalArea(1, 1, D("1.00"))], 123.45)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        compute_cost([LokalArea(1, 1, D("1.00"))], D("1"), stawka_vat=0.08)  # type: ignore[arg-type]


def test_cost_guards() -> None:
    with pytest.raises(MoneyError, match="ujemna"):
        compute_cost([LokalArea(1, 1, D("-1.00"))], D("10"))
    with pytest.raises(MoneyError, match="Cena za m²"):
        compute_cost([LokalArea(1, 1, D("1.00"))], D("-10"))
    with pytest.raises(MoneyError, match="więcej niż raz"):
        compute_cost([LokalArea(1, 1, D("1.00")), LokalArea(1, 2, D("2.00"))], D("10"))
    with pytest.raises(MoneyError, match="Rusztowanie"):
        compute_cost([], D("10"), [OtherPosition("Rusztowanie", "kpl", D("-1"), D("10"))])


# ---------------------------------------------------------------------------------------------- discrepancies


def test_area_by_pion_sums_register_m2() -> None:
    lokale = [LokalArea(1, 3, D("4.10")), LokalArea(2, 3, D("5.25")), LokalArea(3, 5, D("6.60"))]
    assert area_by_pion(lokale) == {3: D("9.35"), 5: D("6.60")}


def test_discrepancies_flags_only_the_off_register_pion() -> None:
    register = {3: D("20.50"), 4: D("18.00"), 5: D("22.10")}
    offer = {3: "20.5", 4: D("18.40"), 5: D("22.10")}  # 20.5 == 20.50: not a discrepancy
    found = find_discrepancies(register, offer)
    assert len(found) == 1
    assert (found[0].pion, found[0].m2_ewidencja, found[0].m2_oferta, found[0].roznica) == (
        4,
        D("18.00"),
        D("18.40"),
        D("0.40"),
    )
    assert_no_floats(found)


def test_discrepancies_missing_sides_and_sign() -> None:
    register = {3: D("10.00"), 4: D("12.00")}
    offer = {4: D("11.75"), 6: D("8.00")}
    found = find_discrepancies(register, offer)
    assert [(d.pion, d.m2_ewidencja, d.m2_oferta, d.roznica) for d in found] == [
        (3, D("10.00"), None, D("-10.00")),  # the offer leaves out pion 3
        (4, D("12.00"), D("11.75"), D("-0.25")),  # offer below register: negative
        (6, None, D("8.00"), D("8.00")),  # the offer prices a pion outside the scope
    ]


def test_discrepancies_tolerance_is_a_grosz() -> None:
    assert find_discrepancies({1: D("10.000")}, {1: D("10.004")}) == []  # rounds to 0.00
    assert find_discrepancies({1: D("10.00")}, {1: D("10.01")})[0].roznica == D("0.01")
    assert find_discrepancies({}, {}) == []
    with pytest.raises(TypeError):
        find_discrepancies({1: 10.0}, {1: D("10")})  # type: ignore[dict-item]


# ---------------------------------------------------------------------------------------------- rozdzielnik


def lokale_b() -> list[RozdzielnikLokal]:
    return [
        RozdzielnikLokal(101, D("4.44"), "1", "Anna Testowa"),
        RozdzielnikLokal(102, D("3.33"), "2", "Jan Przykładowy"),
        RozdzielnikLokal(103, D("5.55"), "3", "Zofia Wymyślona"),
    ]


def test_rozdzielnik_golden_negative_difference() -> None:
    # Cost 7777.77 gross, owners pay 85 %: target = 6611.1045 exactly -> cel 6611.10.
    # Σ m² = 13.32, so the shares are exactly 4.44/13.32 = 1/3, 3.33/13.32 = 1/4, 5.55/13.32 = 5/12.
    #   6611.1045 / 3      = 2203.7015    -> dokladna 2203.70150, kwota 2203.70
    #   6611.1045 / 4      = 1652.776125  -> dokladna 1652.77613, kwota 1652.78
    #   6611.1045 × 5 / 12 = 2754.626875  -> dokladna 2754.62688, kwota 2754.63
    # suma = 6611.11, roznica_fundusz = 6611.10 − 6611.11 = −0.01 (the fund receives a grosz).
    result = compute_rozdzielnik(D("7777.77"), lokale_b(), D("85"))
    assert [r.kwota_dokladna for r in result.rows] == [D("2203.70150"), D("1652.77613"), D("2754.62688")]
    assert [r.kwota for r in result.rows] == [D("2203.70"), D("1652.78"), D("2754.63")]
    assert [r.udzial for r in result.rows] == [D("0.333333"), D("0.250000"), D("0.416667")]
    assert result.m2_razem == D("13.32")
    assert (result.cel, result.suma, result.roznica_fundusz) == (D("6611.10"), D("6611.11"), D("-0.01"))
    assert sum((r.kwota for r in result.rows), D(0)) + result.roznica_fundusz == result.cel
    assert_no_floats(result)


def test_rozdzielnik_golden_positive_difference_awkward_m2() -> None:
    # Cost 12345.67 gross, owners pay 80 %: target = 9876.536 -> cel 9876.54. Σ m² = 17.24.
    #   9876.536 × 5.37 = 53036.99832 / 17.24 = 3076.39201392… -> 3076.39201, 3076.39
    #   9876.536 × 7.81 = 77135.74616 / 17.24 = 4474.23121577… -> 4474.23122, 4474.23
    #   9876.536 × 4.06 = 40098.73616 / 17.24 = 2325.91277030… -> 2325.91277, 2325.91
    # suma = 9876.53, roznica_fundusz = +0.01 (the repair fund covers a grosz).
    lokale = [
        RozdzielnikLokal(1, D("5.37")),
        RozdzielnikLokal(2, D("7.81")),
        RozdzielnikLokal(3, D("4.06")),
    ]
    result = compute_rozdzielnik(D("12345.67"), lokale, D("80"))
    assert [r.kwota_dokladna for r in result.rows] == [D("3076.39201"), D("4474.23122"), D("2325.91277")]
    assert [r.kwota for r in result.rows] == [D("3076.39"), D("4474.23"), D("2325.91")]
    assert (result.cel, result.suma, result.roznica_fundusz) == (D("9876.54"), D("9876.53"), D("0.01"))
    assert result.suma + result.roznica_fundusz == result.cel


@pytest.mark.parametrize(
    ("cost", "kwota", "roznica"),
    [(D("100.00"), D("33.33"), D("0.01")), (D("200.00"), D("66.67"), D("-0.01"))],
)
def test_rozdzielnik_equal_thirds(cost: Decimal, kwota: Decimal, roznica: Decimal) -> None:
    lokale = [RozdzielnikLokal(i, D("1.00")) for i in (1, 2, 3)]
    result = compute_rozdzielnik(cost, lokale, D("100"))
    assert [r.kwota for r in result.rows] == [kwota] * 3
    assert result.cel == cost
    assert result.roznica_fundusz == roznica


def test_rozdzielnik_kwota_rounds_from_exact_not_from_kwota_dokladna() -> None:
    # 20.11 × 1.00 / 20.01 = 1.0049975…: 5 decimals give 1.00500, but the exact value is below 1.005,
    # so kwota is 1.00. Rounding kwota_dokladna again would wrongly give 1.01.
    # The other lokal: 20.11 × 19.01 / 20.01 = 382.2911 / 20.01 = 19.1050025… -> 19.10500, 19.11.
    lokale = [RozdzielnikLokal(1, D("1.00")), RozdzielnikLokal(2, D("19.01"))]
    result = compute_rozdzielnik(D("20.11"), lokale, D("100"))
    first, second = result.rows
    assert (first.kwota_dokladna, first.kwota) == (D("1.00500"), D("1.00"))
    assert (second.kwota_dokladna, second.kwota) == (D("19.10500"), D("19.11"))
    assert (result.cel, result.suma, result.roznica_fundusz) == (D("20.11"), D("20.11"), D("0.00"))


def test_rozdzielnik_fits_the_database_columns_and_keeps_order() -> None:
    result = compute_rozdzielnik(D("7777.77"), lokale_b(), D("85"))
    assert [r.lokal_id for r in result.rows] == [101, 102, 103]
    assert result.rows[1].wlasciciel == "Jan Przykładowy"
    for row in result.rows:
        assert row.kwota_dokladna.as_tuple().exponent == -5  # numeric(14, 5)
        assert row.kwota.as_tuple().exponent == -2  # numeric(12, 2)
    for value in (result.cel, result.suma, result.roznica_fundusz):
        assert value.as_tuple().exponent == -2


def test_rozdzielnik_invariant_on_many_cases() -> None:
    rng = random.Random(42)
    for _ in range(300):
        n = rng.randint(1, 40)
        lokale = [RozdzielnikLokal(i, D(rng.randint(0, 2500)) / 100) for i in range(n)]
        if all(lokal.m2 == 0 for lokal in lokale):
            continue
        cost = D(rng.randint(0, 10_000_000)) / 100
        share = D(rng.choice([0, 3333, 5000, 7500, 8000, 8550, 10000])) / 100
        result = compute_rozdzielnik(cost, lokale, share)
        assert sum((r.kwota for r in result.rows), D(0)) + result.roznica_fundusz == result.cel
        assert abs(result.roznica_fundusz) <= D("0.005") * n
        for row in result.rows:
            assert abs(row.kwota - row.kwota_dokladna) <= D("0.005")
        assert_no_floats(result)


def test_rozdzielnik_zero_share_and_zero_m2_lokal() -> None:
    result = compute_rozdzielnik(D("1000.00"), lokale_b(), D("0"))
    assert {r.kwota for r in result.rows} == {D("0.00")}
    assert (result.cel, result.roznica_fundusz) == (D("0.00"), D("0.00"))
    lokale = [RozdzielnikLokal(1, D("0.00")), RozdzielnikLokal(2, D("2.00"))]
    result = compute_rozdzielnik(D("50.00"), lokale, D("100"))
    assert [r.kwota for r in result.rows] == [D("0.00"), D("50.00")]


def test_rozdzielnik_guards() -> None:
    with pytest.raises(MoneyError, match="Brak lokali"):
        compute_rozdzielnik(D("100"), [], D("100"))
    with pytest.raises(MoneyError, match="Suma przyjętych m² wynosi zero"):
        compute_rozdzielnik(D("100"), [RozdzielnikLokal(1, D("0")), RozdzielnikLokal(2, D("0.00"))], D("100"))
    with pytest.raises(MoneyError, match="od 0 do 100%"):
        compute_rozdzielnik(D("100"), lokale_b(), D("100.01"))
    with pytest.raises(MoneyError, match="ujemny"):
        compute_rozdzielnik(D("-1"), lokale_b(), D("100"))
    with pytest.raises(MoneyError, match="więcej niż raz"):
        compute_rozdzielnik(D("100"), [RozdzielnikLokal(1, D("1")), RozdzielnikLokal(1, D("2"))], D("100"))
    with pytest.raises(MoneyError, match="ujemne"):
        compute_rozdzielnik(D("100"), [RozdzielnikLokal(1, D("-1")), RozdzielnikLokal(2, D("2"))], D("100"))
    with pytest.raises(TypeError):
        compute_rozdzielnik(100.0, lokale_b(), D("100"))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        RozdzielnikLokal(1, 4.44)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------------------------- four eyes


@pytest.mark.parametrize(("computed", "approver"), [("bolek", "bolek"), ("Bolek", " bolek "), (2, 2), (2, "2")])
def test_four_eyes_refuses_self_approval(computed: str | int, approver: str | int) -> None:
    with pytest.raises(FourEyesError) as excinfo:
        check_four_eyes(computed, approver)
    assert str(excinfo.value) == "Zatwierdzić musi inna osoba niż ta, która liczyła."
    assert str(excinfo.value) == FOUR_EYES_MESSAGE
    assert isinstance(excinfo.value, PermissionError)


def test_four_eyes_lets_another_person_approve() -> None:
    assert check_four_eyes("bolek", "lolek") is None
    assert check_four_eyes(2, 3) is None


def test_four_eyes_needs_both_people() -> None:
    with pytest.raises(MoneyError):
        check_four_eyes("bolek", "  ")
    with pytest.raises(MoneyError):
        check_four_eyes("", "lolek")
