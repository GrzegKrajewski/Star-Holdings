"""Owners in the blocks: the email block to mieszkancy (notice, reminder), lista_lokali readiness and votes,
and signing a contract by email or in person (APP_SPEC 6.7, 8.1; docs/BLOCKS.md). RUN_DB_TESTS=1.

Each test creates its own project on Jaśminowa 8 (piony 1–5: 15 lokale with balconies, one owner without
email) and never resets the database. The AI and the mail server are monkeypatched: no real call, no email.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app import config, db, drafts, events, mail, projects
from app.ai import client as ai_client
from app.bloki import email as eb
from app.bloki import lista_lokali
from app.main import app

pytestmark = pytest.mark.db

START = date(2027, 6, 14)
NOTICE = {
    "temat_email": "Remont balkonów – piony 1–5",
    "tresc_email": "Szanowni Państwo,\n\ninformujemy o remoncie balkonów od 14.06.2027.\n\nZ poważaniem\n{podpis}",
    "tekst_klatka": "OGŁOSZENIE\n\nRemont balkonów – piony 1–5\nTermin: od 14.06.2027\n\nAdministrator: {podpis}",
    "tekst_aplikacja": "Remont balkonów w pionach 1–5 od 14.06.2027.",
}
REMINDER = {"temat": "Przypomnienie – gotowość balkonu do remontu",
            "tresc": "Szanowni Państwo,\n\nprzypominamy o remoncie balkonów.\n\nZ poważaniem\n{podpis}"}


def user_id(login: str) -> int:
    return db.row("SELECT id FROM app.uzytkownik WHERE login = %s", (login,))["id"]


def new_project(start: date | None = START, szablon: str = "remont") -> int:
    return projects.create_project("bolek", wspolnota_id=4, budynek_id=7, piony=[1, 2, 3, 4, 5],
                                   owner_id=user_id("bolek"), start_plan=start, szablon=szablon)


def step(pid: int, nazwa: str) -> dict[str, Any]:
    return db.row("SELECT * FROM app.krok_projektu WHERE projekt_id = %s AND nazwa = %s AND usunieto IS NULL",
                  (pid, nazwa))


def readiness(pid: int, lokal_id: int) -> dict[str, Any]:
    return db.row("SELECT gotowosc, gotowosc_kanal, gotowosc_data, gotowosc_opis FROM app.projekt_lokal "
                  "WHERE projekt_id = %s AND lokal_id = %s", (pid, lokal_id))


def demo_today() -> date:
    with db.connection() as conn:
        return events.demo_today(conn)


def no_personal_data(inputs: dict[str, Any], lokale: list[dict[str, Any]]) -> None:
    dumped = json.dumps(inputs, ensure_ascii=False)
    for lokal in lokale:
        assert lokal["wlasciciel"] not in dumped
        assert lokal["telefon"] not in dumped
        assert not lokal["email"] or lokal["email"] not in dumped


def set_ready(c: TestClient, kid: int, lokal_id: int, gotowosc: str, kanal: str = "", data: str = "",
              opis: str = "") -> str:
    """One row of the readiness list, as the table's Zapisz sends it (other rows untouched)."""
    r = c.post(f"/bloki/{kid}/lista", data={f"gotowosc_{lokal_id}": gotowosc, f"kanal_{lokal_id}": kanal,
                                            f"data_{lokal_id}": data, f"opis_{lokal_id}": opis})
    return r.text


@pytest.fixture
def client(db_ready: None) -> TestClient:
    c = TestClient(app)
    assert c.post("/login", data={"login": "Bolek", "haslo": "123"}, follow_redirects=False).status_code == 303
    return c


@pytest.fixture
def ai_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    def fake_run(action: str, inputs: dict[str, Any], **kw: Any) -> ai_client.AIResult:
        calls.append((action, inputs, kw))
        data = NOTICE if action == "ogloszenie" else REMINDER
        return ai_client.AIResult(ok=True, action=action, data=dict(data), key="test", model="test-model")

    monkeypatch.setattr(ai_client, "run", fake_run)
    return calls


@pytest.fixture
def sent_mail(monkeypatch: pytest.MonkeyPatch, db_ready: None) -> list[dict[str, Any]]:
    if not config.env("ALLOWED_EMAIL_PATTERN"):  # the demo's plus-addresses, as in .env.example
        sample = db.row("SELECT email FROM crm.v_lokal WHERE budynek_id = 7 AND email IS NOT NULL LIMIT 1")["email"]
        local, domain = sample.split("@")[0].split("+")[0], sample.split("@")[1]
        monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", rf"^{re.escape(local)}(\+[a-z0-9_-]+)?@{re.escape(domain)}$")
    out: list[dict[str, Any]] = []

    def fake_send(to: Any, subject: str, body: str, *, bcc: Any = (), attachments: Any = ()) -> mail.Sent:
        out.append({"to": list(to), "subject": subject, "body": body, "bcc": list(bcc),
                    "attachments": list(attachments)})
        return mail.Sent("<test@localhost>", mail.CHANNEL_SMTP)

    monkeypatch.setattr(mail, "send", fake_send)
    return out


# --- email to mieszkancy: the notice ----------------------------------------------------------

def test_notice_draft_pdf_and_bcc_send(client: TestClient, ai_calls: list, sent_mail: list) -> None:
    pid = new_project()
    k = step(pid, "Zawiadom mieszkańców")
    lokale = eb.lokale(pid)
    assert len(lokale) == 15
    page = client.get(f"/projekty/{pid}?krok={k['id']}").text
    assert "Blok niedostępny" not in page and "Przygotuj szkic" in page and "Data startu robót" in page

    r = client.post(f"/bloki/{k['id']}/email/przygotuj", data={"co_usunac": eb.CO_USUNAC, "sposob": eb.SPOSOB})
    assert r.status_code == 200
    action, inputs, kw = ai_calls[-1]
    assert action == "ogloszenie" and kw["projekt_id"] == pid and kw["krok_id"] == k["id"]
    assert inputs["piony"] == [1, 2, 3, 4, 5] and inputs["liczba_lokali"] == 15
    assert inputs["terminy"] == {"od": "14.06.2027", "do": "", "oproznic_do": "13.06.2027"}
    assert inputs["co_usunac"] == ["zabudowy", "szklenia", "anteny", "kwiaty", "meble"]
    assert "Jaśminowa 8" in inputs["projekt"]["adres_budynku"]
    assert inputs["kontakt"]["telefon"] and inputs["kontakt"]["email"]
    no_personal_data(inputs, lokale)

    admin = db.row("SELECT a.imie, a.nazwisko FROM crm.administrator a JOIN app.projekt p "
                   "ON p.administrator_id = a.id WHERE p.id = %s", (pid,))
    with_email = sorted(lokal["email"] for lokal in lokale if lokal["email"])
    no_email = [lokal for lokal in lokale if not lokal["email"]]
    assert len(with_email) == 14 and len(no_email) == 1
    page = r.text
    for text in ("Szkic AI", "Do: 14 właścicieli w kopii ukrytej (BCC)", "Tekst na klatkę", "Tekst do aplikacji",
                 "Pobierz PDF na klatkę", 'hx-boost="false"', "Bez e-maila: 1 lok.", no_email[0]["telefon"],
                 no_email[0]["wlasciciel"], f"Administrator: {admin['imie']} {admin['nazwisko']}, tel."):
        assert text in page, text

    d = drafts.latest(k["id"], "ogloszenie")
    assert d["temat"] == NOTICE["temat_email"] and d["zalaczniki"]["tekst_klatka"] == NOTICE["tekst_klatka"]
    assert d["zalaczniki"]["ai"]["ok"] is True

    pdf = client.get(f"/bloki/{k['id']}/email/pdf/{d['id']}")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    assert client.get(f"/bloki/{k['id']}/email/pdf/999999999").status_code == 404

    r = client.post(f"/bloki/{k['id']}/email/przygotuj", data={})
    assert "Najpierw wyślij albo odrzuć obecny szkic." in r.text and len(ai_calls) == 1

    r = client.post(f"/bloki/{k['id']}/email/szkic",
                    data={"wiadomosc_id": d["id"], "decyzja": "wyslij", "temat": d["temat"], "tresc": d["tresc_szkic"]})
    assert "Wysłano do 14 właścicieli w kopii ukrytej (BCC)." in r.text
    assert len(sent_mail) == 1
    m = sent_mail[0]
    assert sorted(m["bcc"]) == with_email and all(mail.allowed(a) for a in m["bcc"])
    assert m["to"] == [drafts.mail_from()]            # owners only in BCC
    assert "{podpis}" not in m["body"]
    assert m["attachments"][0][0].startswith("ogloszenie-") and m["attachments"][0][2].startswith(b"%PDF")
    sent = db.row("SELECT status, tryb FROM app.wiadomosc WHERE id = %s", (d["id"],))
    assert sent["status"] == "przekazana" and sent["tryb"] == "smtp"
    assert "Wysłano: " + d["temat"] in r.text and "PDF na klatkę" in r.text
    assert step(pid, "Zawiadom mieszkańców")["status"] == "w_toku"


def test_notice_needs_a_start_date_from_the_steps_field(client: TestClient, ai_calls: list) -> None:
    pid = new_project(start=None)
    k = step(pid, "Zawiadom mieszkańców")
    r = client.post(f"/bloki/{k['id']}/email/przygotuj", data={})
    assert "Data startu musi być ustalona" in r.text
    assert ai_calls == [] and drafts.latest(k["id"]) is None

    r = client.post(f"/bloki/{k['id']}/pola", data={"data_startu": "2027-06-14"})
    assert "Zapisano: Data startu robót." in r.text
    assert db.row("SELECT start_plan FROM app.projekt WHERE id = %s", (pid,))["start_plan"] == date(2027, 6, 14)
    client.post(f"/bloki/{k['id']}/email/przygotuj", data={})
    assert ai_calls[-1][1]["terminy"]["od"] == "14.06.2027"


def test_refused_recipient_sends_nothing(client: TestClient, ai_calls: list, sent_mail: list,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    pid = new_project()
    k = step(pid, "Zawiadom mieszkańców")
    client.post(f"/bloki/{k['id']}/email/przygotuj", data={})
    d = drafts.latest(k["id"], "ogloszenie")
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", r"^nikt@example\.invalid$")
    r = client.post(f"/bloki/{k['id']}/email/szkic",
                    data={"wiadomosc_id": d["id"], "decyzja": "wyslij", "temat": d["temat"], "tresc": d["tresc_szkic"]})
    assert "nie jest dozwolony" in r.text and sent_mail == []
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (d["id"],))["status"] == "szkic"

    r = client.post(f"/bloki/{k['id']}/email/szkic", data={"wiadomosc_id": d["id"], "decyzja": "odrzuc"})
    assert "Szkic odrzucony." in r.text
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (d["id"],))["status"] == "anulowana"


# --- the reminder -------------------------------------------------------------------------------

def test_reminder_targets_only_lokale_without_an_answer(client: TestClient, ai_calls: list, sent_mail: list) -> None:
    pid = new_project()
    k42, k43 = step(pid, "Zbierz gotowość lokali"), step(pid, "Wyślij przypomnienie")
    lokale = eb.lokale(pid)
    no_email = next(lokal for lokal in lokale if not lokal["email"])
    still_open = [no_email] + [lokal for lokal in lokale if lokal["email"]][:2]
    answered = [lokal for lokal in lokale if lokal not in still_open]
    client.post(f"/bloki/{k42['id']}/lista", data={
        f"gotowosc_{lokal['lokal_id']}": "przeszkoda" if i == 0 else "odmowa" if i == 1 else "gotowy"
        for i, lokal in enumerate(answered)})

    r = client.post(f"/bloki/{k43['id']}/email/przygotuj", data={"co_usunac": "zabudowy, anteny"})
    action, inputs, _ = ai_calls[-1]
    assert action == "przypomnienie"
    assert inputs["lokale_bez_odpowiedzi"] == sorted(lokal["numer_lokalu"] for lokal in still_open)
    assert inputs["co_usunac"] == ["zabudowy", "anteny"] and inputs["terminy"]["odpowiedz_do"] == "13.06.2027"
    no_personal_data(inputs, lokale)
    assert "Do: 2 właścicieli w kopii ukrytej (BCC)" in r.text and no_email["telefon"] in r.text

    d = drafts.latest(k43["id"], "przypomnienie")
    r = client.post(f"/bloki/{k43['id']}/email/szkic",
                    data={"wiadomosc_id": d["id"], "decyzja": "wyslij", "temat": d["temat"], "tresc": d["tresc_szkic"]})
    assert "Wysłano do 2 właścicieli w kopii ukrytej (BCC)." in r.text
    assert sorted(sent_mail[0]["bcc"]) == sorted(lokal["email"] for lokal in still_open if lokal["email"])

    client.post(f"/bloki/{k42['id']}/lista", data={f"gotowosc_{lokal['lokal_id']}": "gotowy" for lokal in still_open})
    r = client.post(f"/bloki/{k43['id']}/email/przygotuj", data={})
    assert "Wszystkie lokale odpowiedziały." in r.text and len(ai_calls) == 1


# --- lista_lokali: readiness --------------------------------------------------------------------

def test_readiness_updates_counts_and_events(client: TestClient) -> None:
    pid = new_project()
    k = step(pid, "Zbierz gotowość lokali")
    lokale = eb.lokale(pid)
    first, second, third = lokale[:3]
    page = client.get(f"/projekty/{pid}?krok={k['id']}").text
    assert "Blok niedostępny" not in page and "bez odpowiedzi" in page
    assert page.count('name="gotowosc_') == 15 and f'form="lista-{k["id"]}"' in page

    r = set_ready(client, k["id"], first["lokal_id"], "gotowy", "telefon")
    assert "Zapisano zmiany w 1 lok." in r
    assert readiness(pid, first["lokal_id"]) == {"gotowosc": "gotowy", "gotowosc_kanal": "telefon",
                                                 "gotowosc_data": demo_today(), "gotowosc_opis": None}
    set_ready(client, k["id"], second["lokal_id"], "przeszkoda", "email", "2027-05-10", "Zabudowa balkonu")
    assert readiness(pid, second["lokal_id"]) == {"gotowosc": "przeszkoda", "gotowosc_kanal": "email",
                                                  "gotowosc_data": date(2027, 5, 10), "gotowosc_opis": "Zabudowa balkonu"}
    set_ready(client, k["id"], third["lokal_id"], "odmowa", "osobiscie")
    assert "Bez zmian." in set_ready(client, k["id"], third["lokal_id"], "odmowa", "osobiscie",
                                     demo_today().isoformat())

    ev = db.rows("SELECT dane FROM app.zdarzenie WHERE krok = %s AND typ = 'gotowosc_zmieniona' ORDER BY id",
                 (str(k["id"]),))
    assert [(e["dane"]["lokal"], e["dane"]["z"], e["dane"]["na"]) for e in ev] == [
        (first["numer_lokalu"], "nie sprawdzono", "gotowy"),
        (second["numer_lokalu"], "nie sprawdzono", "przeszkoda"),
        (third["numer_lokalu"], "nie sprawdzono", "odmowa"),
    ]
    assert step(pid, "Zbierz gotowość lokali")["status"] == "w_toku"

    p = db.row(projects.PROJECT_SQL + " AND p.id = %s", (pid,))
    s = step(pid, "Zbierz gotowość lokali")
    ctx = lista_lokali.context(p, s, s["bloki"]["lista_lokali"], {"login": "bolek", "name": "Bolek"})
    assert {x["etykieta"]: x["n"] for x in ctx["podsumowanie"]} == {
        "gotowy": 1, "bez odpowiedzi": 12, "przeszkoda": 1, "odmowa": 1}

    assert "nieznany status" in set_ready(client, k["id"], first["lokal_id"], "w drodze")
    set_ready(client, k["id"], first["lokal_id"], "nie sprawdzono", "telefon", "2027-05-11")
    assert readiness(pid, first["lokal_id"])["gotowosc_data"] is None  # no answer: no channel, no date


# --- lista_lokali: votes weighted by udział --------------------------------------------------------

def test_vote_totals_are_weighted_by_udzial_in_code() -> None:
    rows = [{"udzial": Decimal("0.300000"), "glos": "za"}, {"udzial": Decimal("0.200000"), "glos": "za"},
            {"udzial": Decimal("0.250000"), "glos": "przeciw"}, {"udzial": Decimal("0.150000"), "glos": "wstrzymuje"},
            {"udzial": Decimal("0.100000"), "glos": None}]
    t = lista_lokali.vote_totals(rows)
    assert (t["za"]["proc"], t["przeciw"]["proc"], t["wstrzymuje"]["proc"], t["brak"]["proc"]) == \
        (Decimal("50.00"), Decimal("25.00"), Decimal("15.00"), Decimal("10.00"))
    assert t["podjeta"] is False                                     # exactly half is not a majority
    rows[4]["glos"] = "za"
    assert lista_lokali.vote_totals(rows)["podjeta"] is True


def test_uchwala_votes_per_lokal_and_its_plain_reminder(client: TestClient, ai_calls: list) -> None:
    pid = projects.create_project("lolek", wspolnota_id=4, budynek_id=7, piony=[], owner_id=user_id("lolek"),
                                  start_plan=None, szablon="uchwala")
    k31, k32 = step(pid, "Zbierz głosy"), step(pid, "Przypomnij o głosowaniu")
    lokale = db.rows("SELECT lokal_id, udzial FROM app.v_lokal_projektu WHERE projekt_id = %s ORDER BY lokal_id", (pid,))
    total = db.row("SELECT count(*) AS n FROM crm.lokal l JOIN crm.klatka k ON k.id = l.klatka_id "
                   "JOIN crm.budynek b ON b.id = k.budynek_id WHERE b.wspolnota_id = 4")["n"]
    assert len(lokale) == total > 15
    r = client.post(f"/bloki/{k31['id']}/lista", data={f"glos_{lokale[0]['lokal_id']}": "za",
                                                        f"glos_{lokale[1]['lokal_id']}": "przeciw"},
                    follow_redirects=True)
    assert "Zapisano zmiany w 2 lok." in r.text and "niepodjęta" in r.text
    share = sum(Decimal(x["udzial"]) for x in lokale)
    expected = (Decimal(lokale[0]["udzial"]) / share * 100).quantize(Decimal("0.01"))
    assert f"{expected}".replace(".", ",") + "%" in r.text
    assert [e["dane"]["na"] for e in db.rows("SELECT dane FROM app.zdarzenie WHERE krok = %s AND typ = 'glos_zapisany' "
                                             "ORDER BY id", (str(k31["id"]),))] == ["za", "przeciw"]
    r = client.post(f"/bloki/{k32['id']}/email/przygotuj", follow_redirects=True)
    assert ai_calls == [] and "Szablon" in r.text and drafts.latest(k32["id"], eb.PLAIN) is not None


# --- signing: by email or in person -----------------------------------------------------------

def test_contract_signed_by_email_then_a_scan_signed_in_person(client: TestClient) -> None:
    pid = new_project()
    k31 = step(pid, "Podpisz umowę – wykonawca")
    firm = db.row("SELECT id, nazwa, email FROM crm.kontrahent WHERE typ = 'wykonawca' ORDER BY id LIMIT 1")
    zarzad = db.row("SELECT email FROM crm.v_zarzad WHERE wspolnota_id = 4 AND email IS NOT NULL LIMIT 1")["email"]
    with db.tx("test", "Test: oferta") as conn:
        conn.execute("INSERT INTO app.oferta (projekt_id, kontrahent_id, status, tor, dane, wybrana) "
                     "VALUES (%s, %s, 'wpisana', 'Wykonawca', %s, true)", (pid, firm["id"], Jsonb({})))
        ids = []
        for sender in (zarzad, firm["email"]):
            fid = conn.execute("INSERT INTO app.plik (nazwa, typ_mime, rozmiar, dane, dodal, dodano) "
                               "VALUES ('umowa_podpisana.pdf', 'application/pdf', 4, %s, 'test', now()) "
                               "RETURNING id", (b"%PDF",)).fetchone()["id"]
            ids.append(conn.execute(
                "INSERT INTO app.email_przychodzacy (message_id, od, temat, otrzymano, pliki) "
                "VALUES (%s, %s, 'Podpisana umowa [test-podpis]', now(), %s) RETURNING id",
                (f"<podpis-{pid}-{fid}@test>", sender, [fid])).fetchone()["id"])
    try:
        page = client.get(f"/projekty/{pid}?krok={k31['id']}").text
        assert "Podpisy" in page and "czekamy na podpisany egzemplarz" in page
        assert "Podpisano osobiście – dołącz skan" in page and "komplet" not in page

        r = client.post(f"/bloki/{k31['id']}/email/podpis", data={"email_id": ids[0], "strona": "zarzad"})
        assert "Dołączono podpisany egzemplarz: Zarząd WM" in r.text and 'pill zakonczony">komplet' not in r.text
        r = client.post(f"/bloki/{k31['id']}/email/podpis", data={"email_id": ids[1], "strona": f"k{firm['id']}"})
        assert f"Dołączono podpisany egzemplarz: {firm['nazwa']}." in r.text and 'pill zakonczony">komplet' in r.text
        assert len(db.rows("SELECT id FROM app.plik WHERE krok = %s", (str(k31["id"]),))) == 2
        r = client.post(f"/bloki/{k31['id']}/email/podpis", data={"email_id": ids[1], "strona": "zarzad"})
        assert "już przypisana" in r.text
    finally:  # leave no test mail in the shared inbox list
        with db.tx("test", "Test: sprzątanie") as conn:
            conn.execute("UPDATE app.email_przychodzacy SET status = 'zignorowany' WHERE id = ANY(%s) AND status = 'nowy'",
                         (ids,))

    k45 = step(pid, "Podpisz protokół otwarcia robót")
    r = client.post(f"/bloki/{k45['id']}/email/osobiscie", data={"data": "2027-06-14", "miejsce": "plac budowy"},
                    files={"plik": ("protokol.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert "Dołączono skan podpisany 14.06.2027 (plac budowy)." in r.text
    assert "Podpisano osobiście: 14.06.2027, plac budowy" in r.text and 'pill zakonczony">komplet' in r.text
    r = client.post(f"/bloki/{k45['id']}/email/osobiscie", data={"data": "", "miejsce": "x"},
                    files={"plik": ("p.pdf", b"%PDF", "application/pdf")})
    assert "Podaj datę podpisania." in r.text
