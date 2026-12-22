"""Synthetic CRM for the demo (APP_SPEC 12): invented people and companies, a fixed random seed.

build_crm() is pure: it returns the rows for every crm table, so tests can check them without
a database. Emails are plus-addresses of the demo inbox, so anything the demo sends lands in an
inbox that can be shown. A few owners have no email; they get a phone call or a printed notice.

The plus-address tags say who the address belongs to, ASCII only ([a-z0-9-]): owners
`lokal-lipowa14-12` (building, lokal number), zarząd members `zarzad-lipowa14-prezes` /
`zarzad-lipowa14-czlonek1`. Contractor and inspector tags (`wykonawca1`, `inspektor1`) stay as
they are: those addresses are part of the stored AI inputs (the inbox analysis), so changing them
would invalidate the saved demo AI answers.
"""

from __future__ import annotations

import random
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

SEED = 42
NO_EMAIL_SHARE = 0.08

FIRST_M = ("Adam", "Andrzej", "Bartosz", "Damian", "Grzegorz", "Henryk", "Jacek", "Jan", "Jerzy", "Kamil",
           "Krzysztof", "Łukasz", "Marek", "Michał", "Paweł", "Piotr", "Rafał", "Robert", "Stanisław",
           "Tomasz", "Wojciech", "Zbigniew")
FIRST_F = ("Agnieszka", "Alicja", "Anna", "Barbara", "Beata", "Danuta", "Ewa", "Grażyna", "Halina",
           "Irena", "Joanna", "Katarzyna", "Magdalena", "Małgorzata", "Maria", "Monika", "Natalia",
           "Renata", "Teresa", "Urszula", "Wanda", "Zofia")
SURNAMES = (("Nowak", "Nowak"), ("Kowalski", "Kowalska"), ("Wiśniewski", "Wiśniewska"), ("Wójcik", "Wójcik"),
            ("Kamiński", "Kamińska"), ("Lewandowski", "Lewandowska"), ("Zieliński", "Zielińska"),
            ("Szymański", "Szymańska"), ("Woźniak", "Woźniak"), ("Dąbrowski", "Dąbrowska"),
            ("Kozłowski", "Kozłowska"), ("Jankowski", "Jankowska"), ("Kwiatkowski", "Kwiatkowska"),
            ("Krawczyk", "Krawczyk"), ("Piotrowski", "Piotrowska"), ("Grabowski", "Grabowska"),
            ("Pawłowski", "Pawłowska"), ("Michalski", "Michalska"), ("Adamczyk", "Adamczyk"),
            ("Dudek", "Dudek"), ("Zając", "Zając"), ("Wieczorek", "Wieczorek"), ("Jabłoński", "Jabłońska"),
            ("Król", "Król"), ("Majewski", "Majewska"), ("Olszewski", "Olszewska"), ("Jaworski", "Jaworska"),
            ("Wróbel", "Wróbel"), ("Malinowski", "Malinowska"), ("Pawlak", "Pawlak"), ("Witkowski", "Witkowska"),
            ("Walczak", "Walczak"), ("Stępień", "Stępień"), ("Górski", "Górska"), ("Rutkowski", "Rutkowska"),
            ("Sikora", "Sikora"), ("Ostrowski", "Ostrowska"), ("Baran", "Baran"), ("Duda", "Duda"),
            ("Szewczyk", "Szewczyk"))


@dataclass(frozen=True)
class Wspolnota:
    id: int
    kod: str
    nazwa: str
    dzielnica: str
    kod_pocztowy: str
    administrator_id: int


@dataclass(frozen=True)
class Budynek:
    id: int
    wspolnota_id: int
    oznaczenie: str
    ulica: str
    numer: str
    rok_budowy: int
    technologia: str
    pietra: int          # floors above the ground floor; lokale on floors 0..pietra
    klatki: int
    na_pietrze: int      # lokale per floor in each klatka


# Administrators 1-3 are created by the seed (Bolek, Lolek, Teresa Wilk).
WSPOLNOTY = (
    Wspolnota(1, "WM-LIP", "Wspólnota Mieszkaniowa Lipowa 14", "Bielany", "01-857", 1),
    Wspolnota(2, "WM-SAS", "Wspólnota Mieszkaniowa Sasanki 3", "Mokotów", "02-693", 2),
    Wspolnota(3, "WM-GRA", "Wspólnota Mieszkaniowa Grabowa 27", "Praga-Południe", "04-178", 1),
    Wspolnota(4, "WM-JAS", "Wspólnota Mieszkaniowa Jaśminowa 8", "Ursynów", "02-777", 3),
)

# Piony are numbered across the building: klatka k holds piony (k-1)*na_pietrze+1 .. k*na_pietrze.
# Lipowa 14 piony 3-5 on floors 1-5 give the demo project's 15 lokale (APP_SPEC 12).
BUDYNKI = (
    Budynek(1, 1, "A", "Lipowa", "14", 1978, "wielka płyta", 5, 3, 2),
    Budynek(2, 1, "B", "Lipowa", "16", 1981, "wielka płyta", 10, 2, 4),
    Budynek(3, 2, "A", "Sasanki", "3", 1964, "cegła", 4, 4, 3),
    Budynek(4, 2, "B", "Sasanki", "5", 1966, "cegła", 4, 2, 3),
    Budynek(5, 3, "A", "Grabowa", "27", 1975, "wielka płyta", 7, 3, 2),
    Budynek(6, 3, "B", "Grabowa", "29", 1987, "wielka płyta", 9, 2, 4),
    Budynek(7, 4, "A", "Jaśminowa", "8", 2004, "monolit", 3, 4, 4),
)

KONTRAHENCI = (  # (typ, nazwa, ulica, numer, kod, tag, uprawnienia)
    ("wykonawca", "Murex Remonty Sp. z o.o.", "Fabryczna", "21", "03-212", "wykonawca1", None),
    ("wykonawca", "Fasadex s.c.", "Przemysłowa", "7", "02-232", "wykonawca2", None),
    ("wykonawca", "Płyta-Serwis Sp. z o.o.", "Magazynowa", "12", "02-652", "wykonawca3", None),
    ("wykonawca", "BetonTech Sp. z o.o.", "Kolejowa", "40", "01-217", "wykonawca4", None),
    ("wykonawca", "Renowa Budownictwo Sp. j.", "Hutnicza", "3", "01-061", "wykonawca5", None),
    ("inspektor nadzoru", "Inspekt-Bud Jan Wrona", "Ogrodowa", "9", "00-896", "inspektor1", "MAZ/0412/PWBKb/09"),
    ("inspektor nadzoru", "Nadzór Techniczny Elżbieta Sowa", "Leśna", "15", "05-090", "inspektor2", "MAZ/1187/POOK/12"),
    ("inspektor nadzoru", "Kontrola Budowlana Piotr Gil", "Polna", "4", "05-500", "inspektor3", "MAZ/0938/PWBKb/11"),
    # the wspólnoty's accounting office: receives the approved rozdzielnik and the invoices (Przekaż do księgowości)
    ("księgowość", "Biuro Rachunkowe Saldo Sp. z o.o.", "Bankowa", "5", "00-950", "ksiegowosc", None),
)

BALCONY_SIZES = ("3.20", "3.85", "4.40", "5.10", "6.25")
FLAT_SIZES = ("36.40", "42.15", "48.60", "53.20", "61.75", "68.30", "74.90")


def _nip(rng: random.Random) -> str:
    """A 10-digit NIP with a valid check digit."""
    while True:
        digits = [rng.randint(1, 9)] + [rng.randint(0, 9) for _ in range(8)]
        check = sum(d * w for d, w in zip(digits, (6, 5, 7, 2, 3, 4, 5, 6, 7), strict=True)) % 11
        if check < 10:
            return "".join(map(str, digits + [check]))


def _phone(rng: random.Random) -> str:
    return f"+48 {rng.choice('5678')}{rng.randint(0, 99):02d} {rng.randint(0, 999):03d} {rng.randint(0, 999):03d}"


def _account(rng: random.Random) -> str:
    d = "".join(str(rng.randint(0, 9)) for _ in range(26))
    return " ".join([d[:2]] + [d[i:i + 4] for i in range(2, 26, 4)])


def _person(rng: random.Random) -> tuple[str, str]:
    if rng.random() < 0.5:
        return rng.choice(FIRST_M), rng.choice(SURNAMES)[0]
    return rng.choice(FIRST_F), rng.choice(SURNAMES)[1]


def slug(text: str) -> str:
    """'Jaśminowa 8' -> 'jasminowa8': lower-case ASCII letters and digits only, for plus-address tags."""
    folded = unicodedata.normalize("NFKD", text.replace("ł", "l").replace("Ł", "L"))
    return re.sub(r"[^a-z0-9]", "", folded.encode("ascii", "ignore").decode().lower())


def _wspolnota_slug(w: Wspolnota) -> str:
    return slug(w.nazwa.removeprefix("Wspólnota Mieszkaniowa"))


def _round6(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def build_crm(plus_address: Callable[[str], str]) -> dict[str, list[tuple]]:
    """Rows for crm.wspolnota, budynek, klatka, wlasciciel, lokal, zarzad_czlonek, kontrahent."""
    rng = random.Random(SEED)
    out: dict[str, list[tuple]] = defaultdict(list)
    used_nips: set[str] = set()

    def nip() -> str:
        while (n := _nip(rng)) in used_nips:
            pass
        used_nips.add(n)
        return n

    for w in WSPOLNOTY:
        out["wspolnota"].append((w.id, w.kod, w.nazwa, w.dzielnica, nip(), w.administrator_id, 2))

    klatka_id = lokal_id = owner_id = 0
    lokale_by_wspolnota: dict[int, list[list]] = defaultdict(list)
    owners_by_wspolnota: dict[int, list[int]] = defaultdict(list)
    for b in BUDYNKI:
        w = WSPOLNOTY[b.wspolnota_id - 1]
        floors = b.pietra + 1
        out["budynek"].append((
            b.id, b.wspolnota_id, b.oznaczenie, b.ulica, b.numer, w.kod_pocztowy, "Warszawa", b.rok_budowy,
            b.technologia, b.pietra, b.klatki, b.na_pietrze, b.klatki * floors * b.na_pietrze,
            1 if b.pietra >= 5 else 0,
        ))
        piony = b.klatki * b.na_pietrze
        flat = {p: Decimal(rng.choice(FLAT_SIZES)) for p in range(1, piony + 1)}
        balcony = {p: Decimal(rng.choice(BALCONY_SIZES)) for p in range(1, piony + 1)}
        numer = 0
        building = slug(f"{b.ulica}{b.numer}")
        for k in range(1, b.klatki + 1):
            klatka_id += 1
            out["klatka"].append((klatka_id, b.id, k))
            for pietro in range(floors):
                for i in range(b.na_pietrze):
                    pion = (k - 1) * b.na_pietrze + i + 1
                    numer += 1
                    lokal_id += 1
                    owner_id += 1
                    imie, nazwisko = _person(rng)
                    email = None if rng.random() < NO_EMAIL_SHARE else plus_address(f"lokal-{building}-{numer}")
                    out["wlasciciel"].append((owner_id, imie, nazwisko, email, _phone(rng), _account(rng)))
                    owners_by_wspolnota[w.id].append(owner_id)
                    area = flat[pion]
                    has_balcony = pietro >= 1
                    lokale_by_wspolnota[w.id].append([
                        lokal_id, klatka_id, owner_id, numer, pietro, pion,
                        1 + int(area // 20), area, None,
                        1 if has_balcony else 0, balcony[pion] if has_balcony else Decimal("0"),
                    ])

    for wid, lokale in lokale_by_wspolnota.items():
        total = sum(lok[7] for lok in lokale)
        for lok in lokale:
            lok[8] = _round6(lok[7] / total)  # udział = share of the wspólnota's floor area
            out["lokal"].append(tuple(lok))

    zarzad_id = 0
    row_of = {row[0]: n for n, row in enumerate(out["wlasciciel"])}
    for w in WSPOLNOTY:
        emails = {row[0]: row[3] for row in out["wlasciciel"]}
        candidates = [o for o in owners_by_wspolnota[w.id] if emails[o]]
        for j, oid in enumerate(rng.sample(candidates, 3)):
            zarzad_id += 1
            out["zarzad_czlonek"].append((zarzad_id, w.id, oid, "prezes zarządu" if j == 0 else "członek zarządu"))
            owner = out["wlasciciel"][row_of[oid]]   # a zarząd member is reached at a zarząd address
            tag = f"zarzad-{_wspolnota_slug(w)}-{'prezes' if j == 0 else f'czlonek{j}'}"
            out["wlasciciel"][row_of[oid]] = (*owner[:3], plus_address(tag), *owner[4:])

    for i, (typ, nazwa, ulica, numer_k, kod, tag, upr) in enumerate(KONTRAHENCI, start=1):
        imie, nazwisko = _person(rng)
        out["kontrahent"].append((
            i, typ, nazwa, nip(), ulica, numer_k, kod, "Warszawa", f"{imie} {nazwisko}",
            plus_address(tag), _phone(rng), _account(rng), upr,
        ))
    return dict(out)


COLUMNS = {
    "wspolnota": "id, kod, nazwa, dzielnica, nip, administrator_id, wymagane_podpisy_zarzadu",
    "budynek": ("id, wspolnota_id, oznaczenie, ulica, numer, kod_pocztowy, miasto, rok_budowy, technologia, "
                "liczba_pieter, liczba_klatek, lokali_na_pietrze, liczba_lokali, ma_winde"),
    "klatka": "id, budynek_id, numer",
    "wlasciciel": "id, imie, nazwisko, email, telefon, rachunek_bankowy",
    "lokal": ("id, klatka_id, wlasciciel_id, numer_lokalu, pietro, pion, liczba_pokoi, powierzchnia_m2, udzial, "
              "liczba_balkonow, powierzchnia_balkonow_m2"),
    "zarzad_czlonek": "id, wspolnota_id, wlasciciel_id, funkcja",
    "kontrahent": ("id, typ, nazwa, nip, ulica, numer, kod_pocztowy, miasto, osoba_kontaktowa, email, telefon, "
                   "rachunek_bankowy, uprawnienia"),
}
INSERT_ORDER = ("wspolnota", "budynek", "klatka", "wlasciciel", "lokal", "zarzad_czlonek", "kontrahent")
