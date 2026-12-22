import re
from collections import defaultdict
from decimal import Decimal

from db import crm_data

INBOX = "vava.demo.case@gmail.com"
ALLOW = re.compile(r"^vava\.demo\.case(\+[a-z0-9_-]+)?@gmail\.com$")


def plus(tag: str) -> str:
    local, _, domain = INBOX.partition("@")
    return f"{local}+{tag}@{domain}"


def test_the_crm_is_deterministic() -> None:
    assert crm_data.build_crm(plus) == crm_data.build_crm(plus)


def test_every_email_is_an_allowlisted_plus_address_and_some_owners_have_none() -> None:
    rows = crm_data.build_crm(plus)
    owner_emails = [r[3] for r in rows["wlasciciel"]]
    assert any(e is None for e in owner_emails)
    for e in [e for e in owner_emails if e] + [r[9] for r in rows["kontrahent"]]:
        assert ALLOW.fullmatch(e), e
    assert len(set(e for e in owner_emails if e)) == len([e for e in owner_emails if e])


def test_the_demo_building_has_15_balcony_lokale_in_piony_3_to_5() -> None:
    rows = crm_data.build_crm(plus)
    klatki_b1 = {r[0] for r in rows["klatka"] if r[1] == 1}
    lok = [r for r in rows["lokal"] if r[1] in klatki_b1 and r[5] in (3, 4, 5)]
    with_balcony = [r for r in lok if r[9] == 1]
    assert len(with_balcony) == 15
    assert all(r[10] > 0 for r in with_balcony)


def test_shares_sum_to_about_one_per_wspolnota_and_values_are_decimal() -> None:
    rows = crm_data.build_crm(plus)
    klatka_b = {r[0]: r[1] for r in rows["klatka"]}
    b_w = {r[0]: r[1] for r in rows["budynek"]}
    total = defaultdict(Decimal)
    for r in rows["lokal"]:
        assert isinstance(r[7], Decimal) and isinstance(r[8], Decimal) and isinstance(r[10], Decimal)
        total[b_w[klatka_b[r[1]]]] += r[8]
    for wid, s in total.items():
        assert abs(s - 1) < Decimal("0.001"), (wid, s)


def test_unique_keys_hold() -> None:
    rows = crm_data.build_crm(plus)
    assert len({(r[1], r[4], r[5]) for r in rows["lokal"]}) == len(rows["lokal"])   # klatka, pietro, pion
    assert len({(r[1], r[3]) for r in rows["lokal"]}) == len(rows["lokal"])         # klatka, numer
    nips = [r[4] for r in rows["wspolnota"]] + [r[3] for r in rows["kontrahent"]]
    assert len(set(nips)) == len(nips)
    assert {r[1] for r in rows["kontrahent"]} == {"wykonawca", "inspektor nadzoru", "księgowość"}


def test_plus_address_tags_say_whose_address_it_is() -> None:
    """Owners: lokal-<building>-<number>; zarząd members: zarzad-<wspólnota>-prezes|czlonekN."""
    rows = crm_data.build_crm(plus)
    tags = {r[0]: r[3].split("+", 1)[1].split("@")[0] for r in rows["wlasciciel"] if r[3]}
    zarzad = {(z[2], z[1], z[3]) for z in rows["zarzad_czlonek"]}
    board = {oid for oid, _, _ in zarzad}
    assert all(re.fullmatch(r"lokal-[a-z0-9]+-\d+", t) for oid, t in tags.items() if oid not in board)
    assert tags[1] == "lokal-lipowa14-1"
    by_wspolnota: dict[int, set[str]] = defaultdict(set)
    for oid, wid, funkcja in zarzad:
        assert re.fullmatch(r"zarzad-[a-z0-9]+-(prezes|czlonek[12])", tags[oid]), tags[oid]
        assert tags[oid].endswith("prezes") == (funkcja == "prezes zarządu")
        by_wspolnota[wid].add(tags[oid].rsplit("-", 1)[0])
    assert by_wspolnota[4] == {"zarzad-jasminowa8"}


def test_contractor_tags_are_unchanged_because_they_are_in_stored_ai_inputs() -> None:
    """The inbox analysis sends the sender address to the AI; the saved demo answers are keyed on it."""
    tags = [r[9].split("+", 1)[1].split("@")[0] for r in crm_data.build_crm(plus)["kontrahent"]]
    assert tags == ["wykonawca1", "wykonawca2", "wykonawca3", "wykonawca4", "wykonawca5",
                    "inspektor1", "inspektor2", "inspektor3", "ksiegowosc"]


def test_the_accounting_office_comes_last_so_earlier_rows_keep_their_values() -> None:
    """Added after the contractors: their NIPs, people and phones (and the AI cache keys) stay as they were."""
    rows = crm_data.build_crm(plus)["kontrahent"]
    office = rows[-1]
    assert office[1:3] == ("księgowość", "Biuro Rachunkowe Saldo Sp. z o.o.") and office[9] == plus("ksiegowosc") and ALLOW.fullmatch(office[9])
    assert rows[1][2] == "Fasadex s.c."


def test_slug_is_ascii() -> None:
    assert crm_data.slug("Jaśminowa 8") == "jasminowa8"
    assert crm_data.slug("Łąkowa 3/5") == "lakowa35"
