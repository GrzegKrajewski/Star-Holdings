"""Money in the blocks: lista_lokali (scope, cost, agreed and accepted m²), the email block's contract letter
with Annex no. 1, and the rozliczenie block (KSeF, rozdzielnik, four eyes, XLSX). APP_SPEC 6.6, 6.7, 10;
checks 16 and 17.

The pure helpers run without a database. The tests marked `db` (RUN_DB_TESTS=1) use the database as it
is (db_ready, no reset): each creates its own project. AI and email are always faked.
"""

from __future__ import annotations

import io
import re
from email.utils import parseaddr
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from psycopg.types.json import Jsonb

from app import config, db, drafts, mail, money, projects
from app.ai import client as ai_client
from app.bloki import koszt as rz
from demo.make_documents import OUT_DIR, documents_data

FOUR_EYES = "Zatwierdzić musi inna osoba niż ta, która liczyła."
REAL_SEND = mail.send   # some tests fake it; the hand-over test spies on the real one in the simulated mailbox


# ============================================================================== fixtures shared by both kinds


@pytest.fixture(scope="module")
def docs() -> dict[str, Any]:
    return documents_data()


def offer(docs: dict[str, Any], kontrahent_id: int) -> dict[str, Any]:
    return next(d for d in docs["documents"] if d["kind"].startswith("oferta") and d["kontrahent_id"] == kontrahent_id)


def offer_dane(doc: dict[str, Any]) -> dict[str, Any]:
    """An offer's fields as analiza_skrzynki stores them in app.oferta.dane (APP_SPEC 8.3): strings."""
    if doc["kind"] == "oferta_inspektor":
        lines = [{"opis": "Nadzór inwestorski – remont balkonów", "jm": "usł.", "ilosc": "1",
                  "cena_jedn_netto": str(doc["net"]), "pion": None, "strona": 1}]
        return {"firma": doc["company"], "nip": doc["nip"], "data": doc["date"].isoformat(),
                "waznosc": f"{doc['validity_days']} dni", "pozycje": lines, "cena_m2_plyty": None,
                "razem_netto": str(doc["net"]), "vat": str(doc["vat"]), "razem_brutto": str(doc["gross"]),
                "termin_realizacji": None, "gwarancja_lat": None, "uwagi": None, "strony": {}}
    lines = [{"opis": ln["opis"], "jm": ln["jm"], "ilosc": str(ln["ilosc"]), "cena_jedn_netto": str(ln["cena_jedn_netto"]),
              "pion": None if ln["pion"] is None else str(ln["pion"]), "strona": 1} for ln in doc["positions"]]
    return {"firma": doc["company"], "nip": doc["nip"], "data": doc["date"].isoformat(),
            "waznosc": f"{doc['validity_days']} dni", "pozycje": lines, "cena_m2_plyty": str(doc["price_per_m2"]),
            "razem_netto": str(doc["net"]), "vat": str(doc["vat"]), "razem_brutto": str(doc["gross"]),
            "termin_realizacji": f"{doc['completion_weeks']} tygodni", "gwarancja_lat": doc["warranty_years"],
            "uwagi": " ".join(doc["notes"]), "strony": {}}


def register_rows(docs: dict[str, Any]) -> list[dict[str, Any]]:
    """The demo project's lokale as LOKALE_SQL returns them, from the synthetic register."""
    return [{"lokal_id": lok["lokal_id"], "pion": lok["pion"], "pietro": lok["pietro"], "numer_lokalu": lok["numer_lokalu"],
             "wlasciciel": f"Właściciel {lok['numer_lokalu']}", "m2_ewidencja": lok["m2"], "m2_umowa": None,
             "m2_umowa_zrodlo": None, "m2_obmiar": None} for lok in docs["demo_project"]["lokale"]]


# ============================================================================== pure helpers


def test_to_dec_reads_polish_and_json_numbers_without_floats() -> None:
    assert rz.to_dec("1 234,50") == Decimal("1234.50")
    assert rz.to_dec("615.00") == Decimal("615.00")
    assert rz.to_dec(0.1) == Decimal("0.1")          # shortest text, not the binary value
    assert rz.to_dec("") is None and rz.to_dec("abc") is None and rz.to_dec(None) is None


def test_parse_m2_rounds_half_up_and_refuses_bad_values() -> None:
    assert rz.parse_m2("4,605", "12") == Decimal("4.61")
    assert rz.parse_m2(" 5.6 ", "12") == Decimal("5.60")
    for bad in ("", "abc", "-1", "10000"):
        with pytest.raises(projects.ActionError):
            rz.parse_m2(bad, "12")


def test_numbers_and_tracks() -> None:
    assert rz.track_short("Wykonawca") == "WYK"
    assert rz.track_short("Inspektor") == "INS"
    assert rz.track_short("Wykonawca B") == "WYK-B"
    assert rz.umowa_numer("PRJ-LIP-2027-01", "Wykonawca") == "UM/PRJ-LIP-2027-01/WYK"
    assert rz.rozdzielnik_numer("PRJ-GRA-2027-01", 2) == "R/PRJ-GRA-2027-01/2"
    assert rz.is_inspector("Inspektor") and not rz.is_inspector("Wykonawca A") and not rz.is_inspector(None)
    assert rz.pion_of("4") == 4 and rz.pion_of("pion 12") == 12 and rz.pion_of(None) is None


def test_vat_rate_from_the_offer_or_8_percent() -> None:
    assert rz.vat_rate({"vat": "1840.00", "razem_netto": "23000.00"}) == Decimal("8")
    assert rz.vat_rate({"vat": "1495.00", "razem_netto": "6500.00"}) == Decimal("23")
    assert rz.vat_rate({"stawka_vat": "5"}) == Decimal("5")
    assert rz.vat_rate({}) == Decimal("8")
    assert rz.vat_rate({"vat": "123.45", "razem_netto": "1000.00"}) == Decimal("8")   # not a standard rate


def test_offer_terms_split_slab_and_other_positions(docs: dict[str, Any]) -> None:
    fasadex = offer(docs, 2)
    terms = rz.offer_terms(offer_dane(fasadex))
    assert terms.cena_m2 == Decimal("615.00") and terms.stawka_vat == Decimal("8")
    assert terms.m2_by_pion == fasadex["m2_by_pion"]          # pion 4 is +1.20 over the register
    assert all("Remont płyty" not in p.opis for _, p in terms.pozycje)
    assert any(pion is None for pion, _ in terms.pozycje)     # scaffolding has no pion
    in_scope = terms.other_positions([3])
    assert all("pion 4" not in p.opis and "pion 5" not in p.opis for p in in_scope)
    assert any(p.opis.startswith("Rusztowania") for p in in_scope)


def test_compute_scope_flags_the_off_register_pion_and_costs_from_the_register(docs: dict[str, Any]) -> None:
    lokale = register_rows(docs)
    fasadex = offer(docs, 2)
    scope = rz.compute_scope(lokale, offer_dane(fasadex), no_offer="brak")
    assert scope.flagged == {4}
    (d,) = scope.rozbieznosci
    assert d.roznica == Decimal("1.20") and d.m2_ewidencja == docs["demo_project"]["m2_by_pion"][4]
    # Cost uses the register m², so it is the offer's net minus the 1.20 m² extra.
    assert scope.koszt is not None
    assert scope.koszt.netto == fasadex["net"] - Decimal("1.20") * Decimal("615.00")
    assert scope.koszt.brutto == scope.koszt.netto + scope.koszt.vat

    murex = offer(docs, 1)
    scope = rz.compute_scope(lokale, offer_dane(murex), no_offer="brak")
    assert scope.rozbieznosci == [] and scope.koszt is not None and scope.koszt.netto == murex["net"]

    none = rz.compute_scope(lokale, None, no_offer="Brak wybranej oferty wykonawcy.")
    assert none.koszt is None and none.blad == "Brak wybranej oferty wykonawcy."


def test_settled_m2_replace_the_register_in_the_cost(docs: dict[str, Any]) -> None:
    lokale = register_rows(docs)
    first = lokale[0]
    first["m2_umowa"] = first["m2_ewidencja"] + Decimal("1.00")
    scope = rz.compute_scope(lokale, offer_dane(offer(docs, 1)), no_offer="")
    assert scope.koszt is not None and scope.koszt.m2_razem == docs["demo_project"]["m2_total"] + Decimal("1.00")
    assert rz.contracted_m2(first) == first["m2_umowa"]
    first["m2_obmiar"] = Decimal("2.00")
    assert rz.accepted_m2(first) == Decimal("2.00")
    assert rz.accepted_m2({"m2_obmiar": None, "m2_umowa": None, "m2_ewidencja": Decimal("3.10")}) == Decimal("3.10")


def test_lump_sum_cost_for_the_inspector(docs: dict[str, Any]) -> None:
    k = rz.lump_sum_cost(offer_dane(offer(docs, 6)))
    assert k is not None
    assert (k.netto, k.stawka_vat, k.vat, k.brutto) == (Decimal("6500.00"), Decimal("23"), Decimal("1495.00"),
                                                         Decimal("7995.00"))
    assert rz.lump_sum_cost({}) is None


def test_stored_result_and_exceptions() -> None:
    wynik = money.compute_rozdzielnik(Decimal("100.00"), [money.RozdzielnikLokal(1, Decimal("1")),
                                                          money.RozdzielnikLokal(2, Decimal("1")),
                                                          money.RozdzielnikLokal(3, Decimal("1"))], Decimal("50"))
    r = {"cena_brutto": Decimal("100.00"), "cel": wynik.cel, "suma": wynik.suma, "roznica_fundusz": wynik.roznica_fundusz}
    pozycje = [{"lokal_id": x.lokal_id, "numer_lokalu": x.lokal_id, "wlasciciel": "", "m2": x.m2,
                "kwota_dokladna": x.kwota_dokladna, "kwota": x.kwota} for x in wynik.rows]
    stored = rz.stored_result(r, pozycje, Decimal("50"))
    assert stored.suma + stored.roznica_fundusz == stored.cel == Decimal("50.00")
    assert [x.kwota for x in stored.rows] == [Decimal("16.67")] * 3 and stored.roznica_fundusz == Decimal("-0.01")
    assert stored.rows[0].udzial == Decimal("0.333333")

    faktury = [{"numer": "FV/1", "kontrola": {"dopasowana": True, "flagi": []}},
               {"numer": "FV/2", "kontrola": {"dopasowana": False, "flagi": ["Kwota poza tolerancją."]}}]
    lokale = [{"numer_lokalu": 7, "m2_obmiar": Decimal("4.20"), "m2_umowa": Decimal("4.60"), "m2_ewidencja": Decimal("4.60")},
              {"numer_lokalu": 8, "m2_obmiar": Decimal("4.60"), "m2_umowa": None, "m2_ewidencja": Decimal("4.60")}]
    assert rz.exceptions(faktury, lokale) == ["Faktura FV/2: Kwota poza tolerancją.",
                                              "Lokal 7: przyjęto 4,20 m², w umowie 4,60 m²."]


def test_line_gross_and_polish_plural() -> None:
    assert rz.line_gross({"netto": "1000.00", "stawka_vat": "8"}) == Decimal("1080.00")
    assert rz.line_gross({"netto": "1000.00", "stawka_vat": "zw"}) == Decimal("1000.00")
    assert rz.plural(1, "rok", "lata", "lat") == "1 rok" and rz.plural(3, "rok", "lata", "lat") == "3 lata"
    assert rz.plural(12, "rok", "lata", "lat") == "12 lat"
    assert rz.fmt_proc(Decimal("8.00")) == "8" and rz.fmt_proc(Decimal("8.50")) == "8,5"


def test_handover_email_lists_the_invoices_the_split_and_both_people() -> None:
    from app.bloki import rozliczenie

    projekt = {"nazwa": "Remont balkonów – WM Grabowa 27, piony 1–2", "wspolnota": "Wspólnota Mieszkaniowa Grabowa 27"}
    r = {"numer": "R/PRJ-GRA-2027-01/1", "obliczyl": "bolek", "zatwierdzil": "lolek", "zatwierdzono": date(2027, 5, 17)}
    rows = [money.RozdzielnikLokal(1, Decimal("4.70"), "8", "A"), money.RozdzielnikLokal(2, Decimal("5.10"), "9", "B")]
    wynik = money.compute_rozdzielnik(Decimal("1000.00"), rows, Decimal("50"))
    faktury = [{"numer": "FV/1", "data": date(2027, 4, 30), "firma": "BetonTech Sp. z o.o.", "nip": "1234567890",
                "brutto": Decimal("43980.30"), "kontrola": {"dopasowana": True, "umowa": "UM/GRA/2027/02"},
                "dzielona_z_wlascicielami": True},
               {"numer": "7/05/2027", "data": date(2027, 5, 4), "firma": "Kontrola Budowlana", "nip": "0987654321",
                "brutto": Decimal("5166.00"), "kontrola": {"dopasowana": False}, "dzielona_z_wlascicielami": False}]
    temat, tresc = rozliczenie.handover_email(projekt, r, wynik, faktury, {"bolek": "Bolek Mazur", "lolek": "Lolek Kowal"},
                                              "Lolek Kowal")
    assert temat == "Rozdzielnik R/PRJ-GRA-2027-01/1 i faktury – Remont balkonów – WM Grabowa 27, piony 1–2"
    assert "- FV/1 z 30.04.2027, BetonTech Sp. z o.o. (NIP 1234567890): 43\u00a0980,30 zł brutto – zgodna z umową nr " \
           "UM/GRA/2027/02; dzielona z właścicielami: tak." in tresc
    assert "7/05/2027 z 04.05.2027" in tresc and "niezgodna z umową; dzielona z właścicielami: nie." in tresc
    assert "udział właścicieli: 50% = 500,00 zł" in tresc and "2 lokali" in tresc
    assert "obliczył(a): Bolek Mazur, zatwierdził(a): Lolek Kowal (17.05.2027)" in tresc
    assert tresc.rstrip().endswith("Dane syntetyczne (demo)") and "@" not in tresc


# ============================================================================== database: helpers


def uid(login: str) -> int:
    return db.row("SELECT id FROM app.uzytkownik WHERE login = %s", (login,))["id"]


def step(pid: int, nr: str) -> dict[str, Any]:
    return db.row("SELECT * FROM app.krok_projektu WHERE projekt_id = %s AND nr = %s AND usunieto IS NULL", (pid, nr))


def new_project(wspolnota: int, budynek: int, piony: list[int]) -> int:
    return projects.create_project("bolek", wspolnota_id=wspolnota, budynek_id=budynek, piony=piony,
                                   owner_id=uid("bolek"), start_plan=None, szablon="remont_z_inspektorem")


def add_offer(pid: int, kontrahent_id: int, tor: str, dane: dict[str, Any], wybrana: bool) -> None:
    with db.tx("test", "Test: oferta") as conn:
        conn.execute("INSERT INTO app.oferta (projekt_id, kontrahent_id, data, status, tor, dane, wybrana) "
                     "VALUES (%s, %s, %s, 'wpisana', %s, %s, %s)",
                     (pid, kontrahent_id, date(2027, 5, 17), tor, Jsonb(dane), wybrana))


def login(name: str) -> TestClient:
    c = TestClient(app_instance())
    assert c.post("/login", data={"login": name, "haslo": "123"}, follow_redirects=False).status_code == 303
    return c


def app_instance() -> Any:
    from app.main import app
    return app


def page(c: TestClient, pid: int, kid: int) -> str:
    r = c.get(f"/projekty/{pid}?krok={kid}")
    assert r.status_code == 200
    assert "Blok niedostępny" not in r.text
    return r.text


def flagged_piony(html: str) -> list[int]:
    return [int(n) for n in re.findall(r'<tr class="flaga">\s*<td>Pion (\d+)</td>', html)]


@pytest.fixture
def fake_ai(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []

    def run(action: str, inputs: dict[str, Any], **_kw: Any) -> ai_client.AIResult:
        calls.append((action, inputs))
        return ai_client.AIResult(ok=True, action=action, key="test", model="test-model",
                                  data={"temat": f"Temat {action}", "tresc": "Szanowni Państwo,\n\nZ poważaniem\n{podpis}"})

    monkeypatch.setattr(ai_client, "run", run)
    return calls


@pytest.fixture
def sent_mail(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    def send(to: Any, subject: str, body: str, *, bcc: Any = (), attachments: Any = ()) -> mail.Sent:
        sent.append({"to": list(to), "subject": subject, "body": body, "attachments": list(attachments)})
        return mail.Sent("<test@local>", mail.CHANNEL_SMTP)

    local, _, domain = config.demo_inbox().partition("@")
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", re.escape(local) + r"\+[A-Za-z0-9._-]+@" + re.escape(domain))
    monkeypatch.setattr(mail, "send", send)
    return sent


# ============================================================================== database: zakres and umowa


@pytest.mark.db
def test_zakres_umowa_flow_check_16(db_ready: None, docs: dict[str, Any], fake_ai: list, sent_mail: list) -> None:
    pid = new_project(1, 1, [3])
    s21, s22, s23, s24 = (step(pid, nr) for nr in ("2.1", "2.2", "2.3", "2.4"))
    bolek = login("Bolek")
    assert "Brak wybranej oferty wykonawcy." in page(bolek, pid, s21["id"])

    # Check 16, part 1: picking piony fills lokale and m² from the register.
    r = bolek.post(f"/bloki/{s21['id']}/lista/piony", data={"piony": ["3", "4", "5"]}, follow_redirects=True)
    assert "Zapisano piony." in r.text
    rows = db.rows("SELECT l.pion, pl.m2_ewidencja FROM app.projekt_lokal pl JOIN crm.lokal l ON l.id = pl.lokal_id "
                   "WHERE pl.projekt_id = %s AND pl.dotyczy", (pid,))
    assert len(rows) == len(docs["demo_project"]["lokale"]) == 15
    by_pion = {p: sum((x["m2_ewidencja"] for x in rows if x["pion"] == p), Decimal(0)) for p in (3, 4, 5)}
    assert by_pion == docs["demo_project"]["m2_by_pion"]
    project = db.row("SELECT zakres, nazwa FROM app.projekt WHERE id = %s", (pid,))
    assert project["zakres"]["wartosci"] == [3, 4, 5] and project["nazwa"].endswith("piony 3–5")
    assert db.row("SELECT status FROM app.krok_projektu WHERE id = %s", (s21["id"],))["status"] == "w_toku"

    # Removing a pion never deletes its lokale; adding it back brings them in again.
    total = db.row("SELECT count(*) AS n FROM app.projekt_lokal WHERE projekt_id = %s", (pid,))["n"]
    bolek.post(f"/bloki/{s21['id']}/lista/piony", data={"piony": ["3", "4"]})
    counts = db.row("SELECT count(*) AS n, count(*) FILTER (WHERE dotyczy) AS d FROM app.projekt_lokal "
                    "WHERE projekt_id = %s", (pid,))
    assert counts["n"] == total and counts["d"] == 10
    bolek.post(f"/bloki/{s21['id']}/lista/piony", data={"piony": ["3", "4", "5"]})

    # Check 16, part 2: the chosen offer's off-register pion is flagged.
    add_offer(pid, 1, "Wykonawca", offer_dane(offer(docs, 1)), wybrana=False)
    add_offer(pid, 2, "Wykonawca", offer_dane(offer(docs, 2)), wybrana=True)
    add_offer(pid, 6, "Inspektor", offer_dane(offer(docs, 6)), wybrana=True)
    html = page(bolek, pid, s21["id"])
    assert flagged_piony(html) == [4]
    assert "Fasadex" in html and "do uzgodnienia" in html

    # 2.2: the discrepancy email (AI draft, faked) and the settled m².
    bolek.post(f"/bloki/{s22['id']}/email/przygotuj")
    action, inputs = fake_ai[-1]
    assert action == "rozbieznosci" and [d["pion"] for d in inputs["rozbieznosci"]] == [4]
    reg4 = rz.fmt(docs["demo_project"]["m2_by_pion"][4])
    assert inputs["rozbieznosci"][0]["m2_ewidencja"] == reg4 == inputs["rozbieznosci"][0]["proponowane_m2"]
    draft = drafts.latest(s22["id"], "rozbieznosci")
    assert draft is not None
    html = page(bolek, pid, s22["id"])
    assert "Szkic AI" in html and "m² uzgodnione" in html

    pion4 = db.rows("SELECT pl.lokal_id, pl.m2_ewidencja FROM app.projekt_lokal pl JOIN crm.lokal l ON l.id = pl.lokal_id "
                    "WHERE pl.projekt_id = %s AND pl.dotyczy AND l.pion = 4 ORDER BY l.pietro", (pid,))
    r = bolek.post(f"/bloki/{s22['id']}/lista", follow_redirects=True,
                   data={f"m2_umowa_{x['lokal_id']}": str(x["m2_ewidencja"]).replace(".", ",") for x in pion4})
    assert f"Zapisano zmiany w {len(pion4)} lok." in r.text
    settled = db.rows("SELECT pl.m2_umowa, pl.m2_ewidencja, pl.m2_umowa_zrodlo FROM app.projekt_lokal pl "
                      "JOIN crm.lokal l ON l.id = pl.lokal_id WHERE pl.projekt_id = %s AND l.pion = 4 AND pl.dotyczy", (pid,))
    assert all(x["m2_umowa"] == x["m2_ewidencja"] and x["m2_umowa_zrodlo"].startswith("uzgodnione z zarządem, ")
               for x in settled)
    assert "uzgodnione" in page(bolek, pid, s21["id"])

    r = bolek.post(f"/bloki/{s22['id']}/email/szkic", follow_redirects=True,
                   data={"wiadomosc_id": draft["id"], "decyzja": "wyslij", "temat": draft["temat"],
                         "tresc": draft["tresc_szkic"]})
    assert "Wysłano (" in r.text
    assert sent_mail and all(parseaddr(m["to"][0])[1].startswith(config.demo_inbox().split("@")[0] + "+")
                         for m in sent_mail)
    assert "Bolek" in sent_mail[0]["body"]          # {podpis} filled after the AI call
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (draft["id"],))["status"] == "przekazana"

    # 2.1: confirm the scope and cost.
    r = bolek.post(f"/bloki/{s21['id']}/lista/potwierdz", follow_redirects=True)
    assert "Zakres i koszt potwierdzone" in r.text
    e = db.row("SELECT dane FROM app.zdarzenie WHERE krok = %s AND typ = 'zakres_potwierdzony'", (str(s21["id"]),))
    expected_net = offer(docs, 2)["net"] - Decimal("1.20") * Decimal("615.00")
    assert Decimal(e["dane"]["netto"]) == expected_net and e["dane"]["rozbieznosci"] == [4]
    assert Decimal(e["dane"]["brutto"]) == Decimal(e["dane"]["netto"]) + Decimal(e["dane"]["vat"])

    # 2.3: annex PDF, the cover letter (which records the contract row once), sent with the annex.
    assert "Pobierz Załącznik nr 1 (PDF)" in page(bolek, pid, s23["id"])
    r = bolek.get(f"/bloki/{s23['id']}/email/zalacznik.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    kod = db.row("SELECT kod FROM app.projekt WHERE id = %s", (pid,))["kod"]
    bolek.post(f"/bloki/{s23['id']}/email/przygotuj")
    umowy = db.rows("SELECT * FROM app.umowa WHERE projekt_id = %s AND numer = %s", (pid, f"UM/{kod}/WYK"))
    assert len(umowy) == 1 and umowy[0]["wartosc_netto"] == expected_net and umowy[0]["kontrahent_id"] == 2
    action, inputs = fake_ai[-1]
    assert action == "pismo_umowa" and inputs["wykonawca"]["nazwa"].startswith("Fasadex")
    assert inputs["warunki"]["wartosc_netto"] == rz.text_pl(expected_net) and inputs["zalaczniki"]
    letter = drafts.latest(s23["id"], "pismo_umowa")
    sent_mail.clear()
    bolek.post(f"/bloki/{s23['id']}/email/szkic",
               data={"wiadomosc_id": letter["id"], "decyzja": "wyslij", "temat": letter["temat"],
                     "tresc": letter["tresc_szkic"]})
    assert sent_mail and all(m["attachments"][0][:2] == ("Zalacznik_nr_1.pdf", "application/pdf")
                             and m["attachments"][0][2].startswith(b"%PDF") for m in sent_mail)

    # 2.4: the inspector's letter (a lump sum, no annex) and contract row.
    bolek.post(f"/bloki/{s24['id']}/email/przygotuj")
    action, inputs = fake_ai[-1]
    assert action == "pismo_umowa" and inputs["warunki"]["wartosc_netto"] == "6 500,00 zł" and not inputs["zalaczniki"]
    ins = db.row("SELECT * FROM app.umowa WHERE projekt_id = %s AND numer = %s", (pid, f"UM/{kod}/INS"))
    assert ins["kontrahent_id"] == 6 and ins["stawka_vat"] == Decimal("23") and ins["wartosc_netto"] == Decimal("6500.00")


# ============================================================================== database: odbiór, faktura, rozdzielnik


@pytest.mark.db
def test_settlement_flow_check_17(seeded: dict[str, int], db_ready: None, docs: dict[str, Any], fake_ai: list,
                                  monkeypatch: pytest.MonkeyPatch) -> None:
    pid = new_project(3, 5, [1, 2])
    s52, s61, s62 = (step(pid, nr) for nr in ("5.2", "6.1", "6.2"))
    with db.tx("test", "Test: umowy") as conn:
        for c in docs["contracts"]:
            conn.execute("INSERT INTO app.umowa (projekt_id, kontrahent_id, numer, data, wartosc_netto, stawka_vat) "
                         "VALUES (%s, %s, %s, %s, %s, %s)",
                         (pid, c["kontrahent_id"], c["numer"], c["data"], c["wartosc_netto"], c["stawka_vat"]))
    bolek = login("Bolek")

    # 5.2: accepted m², one lokal 0.40 m² under the contract.
    lokale = db.rows("SELECT pl.lokal_id, pl.m2_ewidencja, l.numer_lokalu FROM app.projekt_lokal pl "
                     "JOIN crm.lokal l ON l.id = pl.lokal_id WHERE pl.projekt_id = %s AND pl.dotyczy "
                     "ORDER BY l.pion, l.pietro", (pid,))
    values = [x["m2_ewidencja"] for x in lokale]
    values[3] -= Decimal("0.40")
    r = bolek.post(f"/bloki/{s52['id']}/lista", follow_redirects=True,
                   data={f"m2_przyjete_{x['lokal_id']}": str(v).replace(".", ",") for x, v in zip(lokale, values)})
    assert f"Inne niż w umowie: lokal {lokale[3]['numer_lokalu']}." in r.text
    e = db.row("SELECT dane FROM app.zdarzenie WHERE krok = %s AND typ = 'odbior_zapisany'", (str(s52["id"]),))
    assert e["dane"]["rozne"] == [lokale[3]["numer_lokalu"]]
    assert '<tr class="flaga">' in page(bolek, pid, s52["id"])

    # 6.1: KSeF invoices matched to the contracts; a bad file and a duplicate are refused.
    for name in ("faktura_wykonawca4_grabowa27.xml", "faktura_inspektor3_grabowa27.xml"):
        r = bolek.post(f"/bloki/{s61['id']}/rozliczenie/faktura", follow_redirects=True,
                       files={"plik": (name, (OUT_DIR / name).read_bytes(), "application/xml")})
        assert "zgodna z umową" in r.text
    r = bolek.post(f"/bloki/{s61['id']}/rozliczenie/faktura", follow_redirects=True,
                   files={"plik": ("x.xml", (OUT_DIR / "faktura_wykonawca4_grabowa27.xml").read_bytes(), "application/xml")})
    assert "jest już wczytana" in r.text
    r = bolek.post(f"/bloki/{s61['id']}/rozliczenie/faktura", follow_redirects=True,
                   files={"plik": ("zly.xml", b"<nie xml", "application/xml")})
    assert "Plik nie jest poprawnym XML" in r.text
    faktury = db.rows("SELECT * FROM app.faktura WHERE projekt_id = %s ORDER BY id", (pid,))
    assert len(faktury) == 2 and all(f["kontrola"]["dopasowana"] for f in faktury) and all(f["plik_id"] for f in faktury)
    assert {f["kontrola"]["umowa"] for f in faktury} == {c["numer"] for c in docs["contracts"]}

    # 6.2 before any shared invoice: refused with a clear message.
    r = bolek.post(f"/bloki/{s61['id']}/rozliczenie/oblicz", follow_redirects=True)
    assert "Brak faktur dzielonych z właścicielami" in r.text

    slab = next(f for f in faktury if f["kontrahent_id"] == 4)
    bolek.post(f"/bloki/{s61['id']}/rozliczenie/dzielona", data={"faktura_id": slab["id"], "dzielona": "1"})
    assert db.row("SELECT dzielona_z_wlascicielami AS d FROM app.faktura WHERE id = %s", (slab["id"],))["d"] is True
    bolek.post(f"/bloki/{s62['id']}/email/przygotuj", data={"faktura_id": slab["id"]})
    action, inputs = fake_ai[-1]
    assert action == "notatka_faktura" and inputs["dopasowanie"]["zgodna"] is True
    assert inputs["dzielona_z_wlascicielami"] is True and drafts.latest(s62["id"], "notatka_faktura") is not None

    # Check 17: Bolek computes, his approval is refused, Lolek approves, the XLSX downloads and adds up.
    r = bolek.post(f"/bloki/{s61['id']}/rozliczenie/oblicz", follow_redirects=True)
    assert "Obliczono rozdzielnik" in r.text
    rozdz = db.row("SELECT * FROM app.rozdzielnik WHERE projekt_id = %s ORDER BY id DESC LIMIT 1", (pid,))
    pozycje = db.rows("SELECT * FROM app.rozdzielnik_pozycja WHERE rozdzielnik_id = %s", (rozdz["id"],))
    assert rozdz["status"] == "szkic" and rozdz["obliczyl"] == "bolek" and len(pozycje) == len(lokale)
    assert rozdz["cena_brutto"] == slab["brutto"]
    assert rozdz["cel"] == money.round_grosze(slab["brutto"] * Decimal("50") / 100)
    assert sum(p["kwota"] for p in pozycje) == rozdz["suma"]
    assert rozdz["suma"] + rozdz["roznica_fundusz"] == rozdz["cel"]
    changed = next(p for p in pozycje if p["lokal_id"] == lokale[3]["lokal_id"])
    assert changed["m2"] == values[3]                      # accepted m², not the contract's

    r = bolek.get(f"/bloki/{s61['id']}/rozliczenie/xlsx", follow_redirects=True)
    assert "Plik XLSX jest dostępny po zatwierdzeniu rozdzielnika." in r.text

    r = bolek.post(f"/bloki/{s61['id']}/rozliczenie/zatwierdz", data={"rozdzielnik_id": rozdz["id"]},
                   follow_redirects=True)
    assert FOUR_EYES in r.text
    assert db.row("SELECT status FROM app.rozdzielnik WHERE id = %s", (rozdz["id"],))["status"] == "szkic"

    lolek = login("Lolek")
    html = page(lolek, pid, s61["id"])
    assert "Obliczył: Bolek" in html and "Lokal " + str(lokale[3]["numer_lokalu"]) + ": przyjęto" in html
    r = lolek.post(f"/bloki/{s61['id']}/rozliczenie/zatwierdz", data={"rozdzielnik_id": rozdz["id"]},
                   follow_redirects=True)
    assert "Zatwierdzono rozdzielnik" in r.text
    approved = db.row("SELECT * FROM app.rozdzielnik WHERE id = %s", (rozdz["id"],))
    assert approved["status"] == "zatwierdzony" and approved["zatwierdzil"] == "lolek"

    r = lolek.get(f"/bloki/{s61['id']}/rozliczenie/xlsx")
    assert r.status_code == 200 and r.headers["content-type"].startswith(rz.XLSX_MIME)
    ws = load_workbook(io.BytesIO(r.content)).active
    rows = list(ws.iter_rows(values_only=True))
    by_label = {row[0]: row for row in rows if row and isinstance(row[0], str)}
    amounts = [Decimal(str(row[4])) for row in rows[1:1 + len(pozycje)]]
    roznica = Decimal(str(by_label["Różnica zaokrągleń (fundusz remontowy)"][4]))
    cel = Decimal(str(by_label["Do rozdzielenia"][4]))
    assert sum(amounts) + roznica == cel == approved["cel"]
    assert by_label["Obliczył"][1] == "Bolek Mazur" and by_label["Zatwierdził"][1] == "Lolek Kowal"

    # Przekaż do księgowości: an email to the accounting office through mail.send, here in the simulated
    # mailbox (no connection); the allowlist still refuses an address outside it.
    sent: list[dict[str, Any]] = []

    def spy(to: Any, subject: str, body: str, **kw: Any) -> mail.Sent:
        result = REAL_SEND(to, subject, body, **kw)    # raises RecipientRefused before anything is kept
        sent.append({"to": to, "subject": subject, "body": body, **kw})
        return result

    monkeypatch.setattr(mail, "mode", lambda: mail.MODE_DEMO)
    monkeypatch.setattr(mail, "send", spy)
    przekaz = f"/bloki/{s61['id']}/rozliczenie/przekaz"
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", r"nikt@example\.com")
    r = lolek.post(przekaz, data={"rozdzielnik_id": rozdz["id"]}, follow_redirects=True)
    assert "nie jest dozwolony" in r.text
    assert db.row("SELECT status FROM app.rozdzielnik WHERE id = %s", (rozdz["id"],))["status"] == "zatwierdzony"
    assert not db.rows("SELECT id FROM app.wiadomosc WHERE projekt_id = %s AND szablon = 'rozdzielnik_ksiegowosc'", (pid,))

    local, _, domain = config.demo_inbox().partition("@")
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", re.escape(local) + r"(\+[A-Za-z0-9._-]+)?@" + re.escape(domain))
    office = db.row("SELECT id, nazwa, email FROM crm.kontrahent WHERE typ = 'księgowość'")
    assert office["email"] == config.plus_address("ksiegowosc")
    r = lolek.post(przekaz, data={"rozdzielnik_id": rozdz["id"]}, follow_redirects=True)
    xlsx_name = f"Rozdzielnik_{rozdz['numer'].replace('/', '_')}.xlsx"
    invoice_names = [db.row("SELECT nazwa FROM app.plik WHERE id = %s", (f["plik_id"],))["nazwa"] for f in faktury]
    assert (f"Rozdzielnik {rozdz['numer']} przekazany do księgowości ({office['nazwa']}): "
            f"{', '.join([xlsx_name] + invoice_names)} – skrzynka demo, bez sieci.") in r.text
    [message] = sent
    assert message["to"] == f'"{office["nazwa"]} (księgowość)" <{office["email"]}>'
    names = [a[0] for a in message["attachments"]]
    assert names == [xlsx_name] + invoice_names
    assert message["attachments"][0][2][:2] == b"PK"
    assert [a[2] for a in message["attachments"][1:]] == [(OUT_DIR / n).read_bytes() for n in invoice_names]
    assert rozdz["numer"] in message["subject"] and "zatwierdził(a): Lolek Kowal" in message["body"]
    assert all(f["numer"] in message["body"] for f in faktury)
    assert db.row("SELECT status FROM app.rozdzielnik WHERE id = %s", (rozdz["id"],))["status"] == "wyslany"
    w = db.row("SELECT * FROM app.wiadomosc WHERE projekt_id = %s AND szablon = 'rozdzielnik_ksiegowosc'", (pid,))
    assert (w["status"], w["tryb"], w["krok"], w["do_adres"]) == ("przekazana", "demo", str(s61["id"]), office["email"])
    assert w["zalaczniki"]["nazwy_plikow"] == names and len(w["zalaczniki"]["pliki"]) == 3
    stored = db.row("SELECT krok, opis, dane FROM app.plik WHERE id = %s", (w["zalaczniki"]["pliki"][0],))
    assert stored["krok"] == str(s61["id"]) and office["nazwa"] in stored["opis"] and bytes(stored["dane"])[:2] == b"PK"
    e = db.row("SELECT dane FROM app.zdarzenie WHERE krok = %s AND typ = 'rozdzielnik_wyslany'", (str(s61["id"]),))
    assert e["dane"]["kanal"] == "demo" and e["dane"]["pliki"] == names and e["dane"]["do"] == office["nazwa"]
    html = page(lolek, pid, s61["id"])
    assert "Przekazano do księgowości:" in html and office["nazwa"] in html and xlsx_name in html
    assert f"Rozdzielnik przekazany do księgowości: {office['nazwa']} (3 pliki, skrzynka demo, bez sieci)" in html
    assert "Przekazano do księgowości:" in page(lolek, pid, step(pid, "6.3")["id"])   # Zapłać faktury (księgowość)
    assert "Przekazano do księgowości:" not in page(lolek, pid, s62["id"])

    r = lolek.post(przekaz, data={"rozdzielnik_id": rozdz["id"]}, follow_redirects=True)
    assert "już przekazany" in r.text and len(sent) == 1
    r = lolek.post(f"/bloki/{s61['id']}/rozliczenie/oblicz", follow_redirects=True)
    assert "nie można go przeliczyć" in r.text
    types = {e["typ"] for e in db.rows("SELECT typ FROM app.zdarzenie WHERE projekt_id = %s", (pid,))}
    assert {"odbior_zapisany", "faktura_wczytana", "faktura_dzielona", "rozdzielnik_obliczony",
            "rozdzielnik_zatwierdzony", "rozdzielnik_wyslany"} <= types
