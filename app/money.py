"""Cost, discrepancies, rozdzielnik and four eyes (APP_SPEC 6.6 and 10). Pure functions: no database, no I/O.

Money and areas are Decimal. Floats are refused at the door (TypeError), because 0.1 + 0.2 != 0.3 in binary
floating point. Every rounding is ROUND_HALF_UP to grosze (0.01) and happens at the end of a calculation.

Rounding rules, in one place:

- Cost (2.1): each lokal's amount is m² × price per m², exact. Per lokal, per pion and per other position the
  exact value is rounded for display. Every total (slab, other positions, netto) is the sum of the *exact*
  values, rounded once. So the displayed rows may not add up to the displayed total by a grosz or two; the
  total is the correct one. VAT is computed like on a Polish invoice: from the netto already rounded to grosze,
  then rounded; brutto = netto + VAT, so the three numbers always add up on the document.
- Rozdzielnik (6.2, D9): exact share = cost × m² / Σm² × owners' % / 100, kept as an exact fraction.
  kwota_dokladna = exact rounded to 5 decimals, kwota = exact rounded to grosze (from the exact value, never from
  kwota_dokladna, which would round twice). cel = cost × owners' % / 100 rounded to grosze. suma = Σ kwota.
  roznica_fundusz = cel − suma (positive: the repair fund covers it; negative: the fund receives it).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from fractions import Fraction

GROSZ = Decimal("0.01")
EXACT_PLACES = 5  # rozdzielnik_pozycja.kwota_dokladna is numeric(14, 5)
DEFAULT_VAT_PROC = Decimal("8")  # renovation of residential buildings; pass the offer's rate when known

FOUR_EYES_MESSAGE = "Zatwierdzić musi inna osoba niż ta, która liczyła."

# Wide enough that sums and products of numeric(12, 2) values are always exact.
_EXACT = Context(prec=60, rounding=ROUND_HALF_UP)


class MoneyError(ValueError):
    """A calculation cannot be done with these inputs. The message is Polish and can be shown to the user."""


class FourEyesError(PermissionError):
    """The approver is the person who computed the rozdzielnik (APP_SPEC 6.6)."""

    def __init__(self, message: str = FOUR_EYES_MESSAGE) -> None:
        super().__init__(message)


# ---------------------------------------------------------------------------------------------- helpers


def to_decimal(value: Decimal | int | str, name: str = "wartość") -> Decimal:
    """Convert int, str or Decimal to a finite Decimal. Floats and bools raise TypeError."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name}: expected Decimal, int or str, got {type(value).__name__}")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int | str):
        try:
            result = Decimal(value.strip() if isinstance(value, str) else value)
        except ArithmeticError as exc:
            raise MoneyError(f"Niepoprawna liczba ({name}): {value!r}.") from exc
    else:
        raise TypeError(f"{name}: expected Decimal, int or str, got {type(value).__name__}")
    if not result.is_finite():
        raise MoneyError(f"Niepoprawna liczba ({name}): {value!r}.")
    return result


def round_grosze(value: Decimal) -> Decimal:
    """Round half-up to 0.01."""
    return value.quantize(GROSZ, rounding=ROUND_HALF_UP)


def _round_fraction(value: Fraction, places: int) -> Decimal:
    """Round an exact fraction half-up (ties away from zero, as ROUND_HALF_UP) to `places` decimals."""
    scaled = value * 10**places
    quotient, remainder = divmod(abs(scaled.numerator), scaled.denominator)
    if 2 * remainder >= scaled.denominator:
        quotient += 1
    sign = -1 if scaled < 0 else 1
    return Decimal(sign * quotient).scaleb(-places)


def format_amount(value: Decimal, places: int = 2) -> str:
    """Polish display: '12 345,67' (non-breaking space for thousands, comma for decimals). Half-up."""
    quantized = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    text = f"{quantized:,.{places}f}"
    return text.replace(",", "\u00a0").replace(".", ",")


def _sum(values: Iterable[Decimal]) -> Decimal:
    with localcontext(_EXACT):
        return sum(values, Decimal(0))


def _check_unique(ids: Iterable[int]) -> None:
    seen: set[int] = set()
    for lokal_id in ids:
        if lokal_id in seen:
            raise MoneyError(f"Lokal {lokal_id} występuje więcej niż raz.")
        seen.add(lokal_id)


# ---------------------------------------------------------------------------------------------- cost (2.1)


@dataclass(frozen=True)
class LokalArea:
    """A lokal in the scope with its m² (from the register, or the contract m² when set)."""

    lokal_id: int
    pion: int
    m2: Decimal
    numer: str = ""  # shown on documents; falls back to lokal_id
    wlasciciel: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "m2", to_decimal(self.m2, "m2"))

    @property
    def label(self) -> str:
        return self.numer or str(self.lokal_id)


@dataclass(frozen=True)
class OtherPosition:
    """A cost position that is not priced per m² of slab (scaffolding, flashing, ...)."""

    opis: str
    jm: str
    ilosc: Decimal
    cena_jedn_netto: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "ilosc", to_decimal(self.ilosc, "ilosc"))
        object.__setattr__(self, "cena_jedn_netto", to_decimal(self.cena_jedn_netto, "cena_jedn_netto"))


@dataclass(frozen=True)
class LokalCost:
    lokal_id: int
    numer: str
    pion: int
    m2: Decimal
    netto_dokladne: Decimal  # exact m² × price
    netto: Decimal  # rounded for display

    @property
    def label(self) -> str:
        return self.numer or str(self.lokal_id)


@dataclass(frozen=True)
class PionCost:
    pion: int
    liczba_lokali: int
    m2: Decimal
    netto_dokladne: Decimal
    netto: Decimal  # the pion's exact sum, rounded once


@dataclass(frozen=True)
class PositionCost:
    opis: str
    jm: str
    ilosc: Decimal
    cena_jedn_netto: Decimal
    netto_dokladne: Decimal
    netto: Decimal


@dataclass(frozen=True)
class CostResult:
    cena_m2_netto: Decimal
    stawka_vat: Decimal  # percent, e.g. Decimal("8")
    lokale: tuple[LokalCost, ...]
    piony: tuple[PionCost, ...]  # ascending by pion
    pozycje: tuple[PositionCost, ...]
    m2_razem: Decimal
    netto_plyty: Decimal  # Σ exact lokal amounts, rounded once
    netto_pozycji: Decimal  # Σ exact other positions, rounded once
    netto_dokladne: Decimal
    netto: Decimal  # Σ of all exact values, rounded once
    vat: Decimal  # netto × stawka / 100, rounded
    brutto: Decimal  # netto + vat


def compute_cost(
    lokale: Iterable[LokalArea],
    cena_m2_netto: Decimal | int | str,
    pozycje: Iterable[OtherPosition] = (),
    *,
    stawka_vat: Decimal | int | str = DEFAULT_VAT_PROC,
) -> CostResult:
    """Cost (2.1): Σ m² × net price per m² plus other positions, per lokal, per pion and in total."""
    lokale = tuple(lokale)
    pozycje = tuple(pozycje)
    price = to_decimal(cena_m2_netto, "cena_m2_netto")
    rate = to_decimal(stawka_vat, "stawka_vat")
    if price < 0:
        raise MoneyError("Cena za m² nie może być ujemna.")
    if rate < 0:
        raise MoneyError("Stawka VAT nie może być ujemna.")
    _check_unique(lokal.lokal_id for lokal in lokale)

    with localcontext(_EXACT):
        lokal_costs: list[LokalCost] = []
        for lokal in lokale:
            if lokal.m2 < 0:
                raise MoneyError(f"Powierzchnia lokalu {lokal.label} nie może być ujemna.")
            exact = lokal.m2 * price
            lokal_costs.append(
                LokalCost(lokal.lokal_id, lokal.numer, lokal.pion, lokal.m2, exact, round_grosze(exact))
            )

        pion_costs: list[PionCost] = []
        for pion in sorted({cost.pion for cost in lokal_costs}):
            rows = [cost for cost in lokal_costs if cost.pion == pion]
            exact = _sum(cost.netto_dokladne for cost in rows)
            m2 = _sum(cost.m2 for cost in rows)
            pion_costs.append(PionCost(pion, len(rows), m2, exact, round_grosze(exact)))

        position_costs: list[PositionCost] = []
        for position in pozycje:
            if position.ilosc < 0 or position.cena_jedn_netto < 0:
                raise MoneyError(f"Pozycja „{position.opis}”: ilość i cena nie mogą być ujemne.")
            exact = position.ilosc * position.cena_jedn_netto
            position_costs.append(
                PositionCost(
                    position.opis,
                    position.jm,
                    position.ilosc,
                    position.cena_jedn_netto,
                    exact,
                    round_grosze(exact),
                )
            )

        slab_exact = _sum(cost.netto_dokladne for cost in lokal_costs)
        positions_exact = _sum(cost.netto_dokladne for cost in position_costs)
        netto_exact = slab_exact + positions_exact
        netto = round_grosze(netto_exact)
        vat = round_grosze(netto * rate / 100)
        return CostResult(
            cena_m2_netto=price,
            stawka_vat=rate,
            lokale=tuple(lokal_costs),
            piony=tuple(pion_costs),
            pozycje=tuple(position_costs),
            m2_razem=_sum(cost.m2 for cost in lokal_costs),
            netto_plyty=round_grosze(slab_exact),
            netto_pozycji=round_grosze(positions_exact),
            netto_dokladne=netto_exact,
            netto=netto,
            vat=vat,
            brutto=netto + vat,
        )


# ---------------------------------------------------------------------------------------------- discrepancies (2.1)


@dataclass(frozen=True)
class PionDiscrepancy:
    pion: int
    m2_ewidencja: Decimal | None  # None: the pion is not in the register scope
    m2_oferta: Decimal | None  # None: the offer does not price this pion
    roznica: Decimal  # oferta − ewidencja (a missing side counts as 0), rounded to 0.01


def area_by_pion(lokale: Iterable[LokalArea]) -> dict[int, Decimal]:
    """Register m² summed per pion."""
    totals: dict[int, Decimal] = {}
    with localcontext(_EXACT):
        for lokal in lokale:
            totals[lokal.pion] = totals.get(lokal.pion, Decimal(0)) + lokal.m2
    return totals


def find_discrepancies(
    ewidencja: Mapping[int, Decimal | int | str],
    oferta: Mapping[int, Decimal | int | str],
) -> list[PionDiscrepancy]:
    """Piony whose offer m² differ from the register m². A difference that rounds to 0.00 is not one."""
    register = {pion: to_decimal(m2, f"m2 ewidencja, pion {pion}") for pion, m2 in ewidencja.items()}
    offer = {pion: to_decimal(m2, f"m2 oferta, pion {pion}") for pion, m2 in oferta.items()}
    found: list[PionDiscrepancy] = []
    with localcontext(_EXACT):
        for pion in sorted(register.keys() | offer.keys()):
            in_register = register.get(pion)
            in_offer = offer.get(pion)
            difference = round_grosze((in_offer or Decimal(0)) - (in_register or Decimal(0)))
            if difference != 0:
                found.append(PionDiscrepancy(pion, in_register, in_offer, difference))
    return found


# ---------------------------------------------------------------------------------------------- rozdzielnik (6.2)


@dataclass(frozen=True)
class RozdzielnikLokal:
    """A lokal in the rozdzielnik with its accepted m² (odbiór)."""

    lokal_id: int
    m2: Decimal
    numer: str = ""
    wlasciciel: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "m2", to_decimal(self.m2, "m2"))


@dataclass(frozen=True)
class RozdzielnikRow:
    """One line of rozdzielnik_pozycja, plus the fields the sheet shows."""

    lokal_id: int
    numer: str
    wlasciciel: str
    m2: Decimal
    udzial: Decimal  # the lokal's share of Σ accepted m², as a fraction (0.333333), display only
    kwota_dokladna: Decimal  # 5 decimals
    kwota: Decimal  # grosze

    @property
    def label(self) -> str:
        return self.numer or str(self.lokal_id)


@dataclass(frozen=True)
class RozdzielnikResult:
    koszt_brutto: Decimal  # shared slab cost from invoices, gross
    udzial_wlascicieli_proc: Decimal  # owners' share in percent
    m2_razem: Decimal
    rows: tuple[RozdzielnikRow, ...]  # in input order
    cel: Decimal
    suma: Decimal
    roznica_fundusz: Decimal  # cel − suma (D9)


def compute_rozdzielnik(
    koszt_brutto: Decimal | int | str,
    lokale: Iterable[RozdzielnikLokal],
    udzial_wlascicieli_proc: Decimal | int | str,
) -> RozdzielnikResult:
    """Rozdzielnik (6.2): split the gross slab cost by accepted m² and the owners' share; difference to the fund."""
    lokale = tuple(lokale)
    cost = to_decimal(koszt_brutto, "koszt_brutto")
    share = to_decimal(udzial_wlascicieli_proc, "udzial_wlascicieli_proc")
    if not lokale:
        raise MoneyError("Brak lokali do rozdzielnika.")
    if cost < 0:
        raise MoneyError("Koszt do rozdzielenia nie może być ujemny.")
    if not 0 <= share <= 100:
        raise MoneyError("Udział właścicieli musi mieścić się w przedziale od 0 do 100%.")
    _check_unique(lokal.lokal_id for lokal in lokale)
    for lokal in lokale:
        if lokal.m2 < 0:
            raise MoneyError(f"Przyjęte m² lokalu {lokal.numer or lokal.lokal_id} nie mogą być ujemne.")
    total_m2 = _sum(lokal.m2 for lokal in lokale)
    if total_m2 == 0:
        raise MoneyError("Suma przyjętych m² wynosi zero, nie ma czego rozdzielić.")

    # Exact rational arithmetic: a third of a grosz stays a third until the final rounding.
    target_exact = Fraction(cost) * Fraction(share) / 100
    rows: list[RozdzielnikRow] = []
    for lokal in lokale:
        part = Fraction(lokal.m2) / Fraction(total_m2)
        exact = target_exact * part
        rows.append(
            RozdzielnikRow(
                lokal_id=lokal.lokal_id,
                numer=lokal.numer,
                wlasciciel=lokal.wlasciciel,
                m2=lokal.m2,
                udzial=_round_fraction(part, 6),
                kwota_dokladna=_round_fraction(exact, EXACT_PLACES),
                kwota=_round_fraction(exact, 2),
            )
        )
    cel = _round_fraction(target_exact, 2)
    suma = _sum(row.kwota for row in rows)
    return RozdzielnikResult(
        koszt_brutto=cost,
        udzial_wlascicieli_proc=share,
        m2_razem=total_m2,
        rows=tuple(rows),
        cel=cel,
        suma=suma,
        roznica_fundusz=cel - suma,
    )


# ---------------------------------------------------------------------------------------------- four eyes (6.6)


def _same_person(a: str | int, b: str | int) -> bool:
    return str(a).strip().casefold() == str(b).strip().casefold()


def check_four_eyes(obliczyl: str | int, zatwierdzajacy: str | int) -> None:
    """Raise FourEyesError when the approver is the user who computed. Compares logins or ids, ignoring case."""
    if not str(obliczyl).strip() or not str(zatwierdzajacy).strip():
        raise MoneyError("Brak osoby, która liczyła, lub osoby zatwierdzającej.")
    if _same_person(obliczyl, zatwierdzajacy):
        raise FourEyesError()
