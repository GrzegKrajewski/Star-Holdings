"""Panels komunikat and gotowosc (APP_SPEC 6.7, 8.1; to-be map 4.1–4.3). RUN_DB_TESTS=1.

Each test creates its own project on Jaśminowa 8 (piony 1–5: 15 lokale with balconies, one owner without
email) and never resets the database. The AI and the mail server are monkeypatched: no real call, no email.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import config, db, drafts, events, mail, projects
from app.ai import client as ai_client
from app.main import app
from app.panels import mieszkancy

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


def new_project(start: date | None = START) -> int:
    return projects.create_project("bolek", wspolnota_id=4, budynek_id=7, piony=[1, 2, 3, 4, 5],
                                   owner_id=user_id("bolek"), start_plan=start, szablon="remont_balkonow_z_inspektorem")


def step(pid: int, nazwa: str) -> dict[str, Any]:
    return db.row("SELECT * FROM app.krok_projektu WHERE projekt_id = %s AND nazwa = %s AND usunieto IS NULL",
                  (pid, nazwa))


def project(pid: int) -> dict[str, Any]:
    return db.row(projects.PROJECT_SQL + " AND p.id = %s", (pid,))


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
        out.append({"to": list(to), "subject": subject, "body": body, "bcc": list(bcc)})
        return mail.Sent("<test@localhost>", mail.CHANNEL_SMTP)

    monkeypatch.setattr(mail, "send", fake_send)
    return out



# --- komunikat: ogłoszenie --------------------------------------------------------------------

def test_notice_draft_pdf_and_bcc_send(client: TestClient, ai_calls: list, sent_mail: list) -> None:
    pid = new_project()
    k = step(pid, "Zawiadom mieszkańców")
    lokale = mieszkancy.lokale(pid)
    assert len(lokale) == 15
    page = client.get(f"/projekty/{pid}?krok={k['id']}").text
    assert "Panel niedostępny" not in page and "Przygotuj ogłoszenie" in page

    r = client.post(f"/panel/komunikat/{k['id']}/przygotuj",
                    data={"co_usunac": mieszkancy.CO_USUNAC, "sposob": mieszkancy.SPOSOB})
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
    assert "Panel niedostępny" not in page
    for text in ("Szkic AI", "Do: 14 właścicieli w kopii ukrytej (BCC)", "Tekst na klatkę", "Tekst do aplikacji",
                 "Pobierz PDF na klatkę", 'hx-boost="false"', "Telefonicznie", no_email[0]["telefon"],
                 no_email[0]["wlasciciel"], f"Administrator: {admin['imie']} {admin['nazwisko']}, tel."):
        assert text in page, text

    d = drafts.latest(k["id"], "ogloszenie")
    assert d["temat"] == NOTICE["temat_email"] and d["zalaczniki"]["tekst_klatka"] == NOTICE["tekst_klatka"]
    assert d["zalaczniki"]["ai"]["ok"] is True

    pdf = client.get(f"/panel/komunikat/{k['id']}/pdf/{d['id']}")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    assert client.get(f"/panel/komunikat/{k['id']}/pdf/999999999").status_code == 404

    r = client.post(f"/panel/komunikat/{k['id']}/przygotuj", data={})
    assert "Najpierw wyślij albo odrzuć obecny szkic." in r.text and len(ai_calls) == 1

    r = client.post(f"/panel/komunikat/{k['id']}/szkic",
                    data={"wiadomosc_id": d["id"], "decyzja": "wyslij", "temat": d["temat"], "tresc": d["tresc_szkic"]})
    assert "Wysłano do 14 właścicieli w kopii ukrytej (BCC)." in r.text
    assert len(sent_mail) == 1
    m = sent_mail[0]
    assert sorted(m["bcc"]) == with_email
    assert all(mail.allowed(a) for a in m["bcc"])
    assert m["to"] == [drafts.mail_from()]            # owners only in BCC
    assert "{podpis}" not in m["body"]
    sent = db.row("SELECT status, tryb FROM app.wiadomosc WHERE id = %s", (d["id"],))
    assert sent["status"] == "przekazana" and sent["tryb"] == "smtp"
    assert "Wysłane" in r.text and "14 adresatów w kopii ukrytej" in r.text
    assert client.get(f"/panel/komunikat/{k['id']}/pdf/{d['id']}").content.startswith(b"%PDF")
    assert step(pid, "Zawiadom mieszkańców")["status"] == "w_toku"


def test_notice_needs_a_start_date(client: TestClient, ai_calls: list) -> None:
    pid = new_project(start=None)
    k = step(pid, "Zawiadom mieszkańców")
    r = client.post(f"/panel/komunikat/{k['id']}/przygotuj", data={})
    assert "Data startu musi być ustalona" in r.text
    assert ai_calls == [] and drafts.latest(k["id"]) is None

    r = client.post(f"/panel/komunikat/{k['id']}/terminy", data={"start_plan": "2027-06-14", "koniec_plan": "2027-06-01"})
    assert "Koniec robót nie może być przed startem." in r.text
    r = client.post(f"/panel/komunikat/{k['id']}/terminy", data={"start_plan": "2027-06-14", "koniec_plan": "2027-07-30"})
    assert "Zapisano terminy robót." in r.text
    p = db.row("SELECT start_plan, koniec_plan FROM app.projekt WHERE id = %s", (pid,))
    assert (p["start_plan"], p["koniec_plan"]) == (date(2027, 6, 14), date(2027, 7, 30))
    assert db.row("SELECT count(*) AS n FROM app.zdarzenie WHERE krok = %s AND typ = 'terminy_zmienione'",
                  (str(k["id"]),))["n"] == 1

    client.post(f"/panel/komunikat/{k['id']}/przygotuj", data={})
    assert ai_calls[-1][1]["terminy"] == {"od": "14.06.2027", "do": "30.07.2027", "oproznic_do": "13.06.2027"}


def test_refused_recipient_sends_nothing(client: TestClient, ai_calls: list, sent_mail: list,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    pid = new_project()
    k = step(pid, "Zawiadom mieszkańców")
    client.post(f"/panel/komunikat/{k['id']}/przygotuj", data={})
    d = drafts.latest(k["id"], "ogloszenie")
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", r"^nikt@example\.invalid$")
    r = client.post(f"/panel/komunikat/{k['id']}/szkic",
                    data={"wiadomosc_id": d["id"], "decyzja": "wyslij", "temat": d["temat"], "tresc": d["tresc_szkic"]})
    assert "nie jest dozwolony" in r.text and sent_mail == []
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (d["id"],))["status"] == "szkic"

    r = client.post(f"/panel/komunikat/{k['id']}/szkic", data={"wiadomosc_id": d["id"], "decyzja": "odrzuc"})
    assert "Szkic odrzucony." in r.text
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (d["id"],))["status"] == "anulowana"


# --- komunikat: przypomnienie ------------------------------------------------------------------

def test_reminder_targets_only_lokale_without_an_answer(client: TestClient, ai_calls: list, sent_mail: list) -> None:
    pid = new_project()
    k42, k43 = step(pid, "Gotowość balkonów"), step(pid, "Przypomnienie (T-7)")
    lokale = mieszkancy.lokale(pid)
    no_email = next(lokal for lokal in lokale if not lokal["email"])
    still_open = [no_email] + [lokal for lokal in lokale if lokal["email"]][:2]
    answered = [lokal for lokal in lokale if lokal not in still_open]
    for i, lokal in enumerate(answered):
        mieszkancy.set_readiness("bolek", k42["id"], lokal["lokal_id"],
                                 gotowosc="przeszkoda" if i == 0 else "odmowa" if i == 1 else "gotowy")

    page = client.get(f"/projekty/{pid}?krok={k43['id']}").text
    assert "Panel niedostępny" not in page and "Przygotuj przypomnienie" in page
    r = client.post(f"/panel/komunikat/{k43['id']}/przygotuj", data={"co_usunac": "zabudowy, anteny"})
    action, inputs, _ = ai_calls[-1]
    assert action == "przypomnienie"
    assert inputs["lokale_bez_odpowiedzi"] == sorted(lokal["numer_lokalu"] for lokal in still_open)
    assert inputs["co_usunac"] == ["zabudowy", "anteny"] and inputs["terminy"]["odpowiedz_do"] == "13.06.2027"
    no_personal_data(inputs, lokale)
    assert "Do: 2 właścicieli w kopii ukrytej (BCC)" in r.text
    assert "Telefonicznie" in r.text and no_email["telefon"] in r.text

    d = drafts.latest(k43["id"], "przypomnienie")
    r = client.post(f"/panel/komunikat/{k43['id']}/szkic",
                    data={"wiadomosc_id": d["id"], "decyzja": "wyslij", "temat": d["temat"], "tresc": d["tresc_szkic"]})
    assert "Wysłano do 2 właścicieli w kopii ukrytej (BCC)." in r.text
    assert sorted(sent_mail[0]["bcc"]) == sorted(lokal["email"] for lokal in still_open if lokal["email"])

    for lokal in still_open:
        mieszkancy.set_readiness("bolek", k42["id"], lokal["lokal_id"], gotowosc="gotowy")
    assert "Wszystkie lokale odpowiedziały." in client.get(f"/projekty/{pid}?krok={k43['id']}").text
    r = client.post(f"/panel/komunikat/{k43['id']}/przygotuj", data={})
    assert "Wszystkie lokale odpowiedziały." in r.text and len(ai_calls) == 1


# --- gotowosc ----------------------------------------------------------------------------------

def test_readiness_updates_counts_and_events(client: TestClient) -> None:
    pid = new_project()
    k = step(pid, "Gotowość balkonów")
    lokale = mieszkancy.lokale(pid)
    first, second, third = lokale[:3]
    page = client.get(f"/projekty/{pid}?krok={k['id']}").text
    assert "Panel niedostępny" not in page and "bez odpowiedzi" in page and page.count("<form class=\"akcje\"") == 15
    url = f"/panel/gotowosc/{k['id']}/lokal/"

    r = client.post(url + str(first["lokal_id"]), data={"gotowosc": "gotowy", "kanal": "telefon", "data": "", "opis": ""})
    assert f"Lokal {first['numer_lokalu']}: gotowy." in r.text
    assert readiness(pid, first["lokal_id"]) == {"gotowosc": "gotowy", "gotowosc_kanal": "telefon",
                                                 "gotowosc_data": demo_today(), "gotowosc_opis": None}
    client.post(url + str(second["lokal_id"]),
                data={"gotowosc": "przeszkoda", "kanal": "email", "data": "2027-05-10", "opis": "Zabudowa balkonu"})
    assert readiness(pid, second["lokal_id"]) == {"gotowosc": "przeszkoda", "gotowosc_kanal": "email",
                                                  "gotowosc_data": date(2027, 5, 10), "gotowosc_opis": "Zabudowa balkonu"}
    client.post(url + str(third["lokal_id"]), data={"gotowosc": "odmowa", "kanal": "osobiscie"})
    client.post(url + str(third["lokal_id"]), data={"gotowosc": "odmowa", "kanal": "osobiscie"})  # no change

    ev = db.rows("SELECT dane FROM app.zdarzenie WHERE krok = %s AND typ = 'gotowosc_zmieniona' ORDER BY id",
                 (str(k["id"]),))
    assert [(e["dane"]["lokal"], e["dane"]["z"], e["dane"]["na"]) for e in ev] == [
        (first["numer_lokalu"], "nie sprawdzono", "gotowy"),
        (second["numer_lokalu"], "nie sprawdzono", "przeszkoda"),
        (third["numer_lokalu"], "nie sprawdzono", "odmowa"),
    ]
    assert step(pid, "Gotowość balkonów")["status"] == "w_toku"

    ctx = mieszkancy.gotowosc_panel(project(pid), step(pid, "Gotowość balkonów"), {"login": "bolek", "name": "Bolek"})
    assert {s["etykieta"]: s["n"] for s in ctx["podsumowanie"]} == {
        "gotowy": 1, "bez odpowiedzi": 12, "przeszkoda": 1, "odmowa": 1}
    assert [r["dot"] for r in ctx["lokale"][:4]] == ["zakonczony", "zablokowany", "zablokowany", ""]

    r = client.post(url + str(first["lokal_id"]), data={"gotowosc": "w drodze"})
    assert "Wybierz status gotowości." in r.text
    r = client.post(url + str(first["lokal_id"]), data={"gotowosc": "nie sprawdzono", "kanal": "telefon",
                                                        "data": "2027-05-11"})
    assert readiness(pid, first["lokal_id"])["gotowosc_data"] is None  # no answer: no channel, no date

    # From HTMX the panel refreshes in place: no flash; an error reloads the page.
    r = client.post(url + str(first["lokal_id"]), data={"gotowosc": "gotowy"}, headers={"HX-Request": "true"})
    assert r.status_code == 200 and 'id="panel-typu"' in r.text and "Lokal " not in r.text.split('id="panel-typu"')[0]
    r = client.post(url + str(first["lokal_id"]), data={"gotowosc": "?"}, headers={"HX-Request": "true"})
    assert r.headers.get("HX-Refresh") == "true"
    other = db.row("SELECT lokal_id FROM app.projekt_lokal WHERE projekt_id = %s AND NOT dotyczy LIMIT 1", (pid,))
    r = client.post(url + str(other["lokal_id"]), data={"gotowosc": "gotowy"})
    assert "Ten lokal nie należy do zakresu projektu." in r.text


def test_obstacles_step_lists_the_chase_list_first(client: TestClient) -> None:
    pid = new_project()
    k = step(pid, "Usuń przeszkody")
    lokale = mieszkancy.lokale(pid)
    mieszkancy.set_readiness("bolek", k["id"], lokale[3]["lokal_id"], gotowosc="przeszkoda", kanal="telefon",
                             opis="Szklenie balkonu")
    mieszkancy.set_readiness("bolek", k["id"], lokale[7]["lokal_id"], gotowosc="odmowa")
    mieszkancy.set_readiness("bolek", k["id"], lokale[0]["lokal_id"], gotowosc="gotowy")

    page = client.get(f"/projekty/{pid}?krok={k['id']}").text
    assert "Panel niedostępny" not in page and "Do kontaktu" in page and "Pozostałe lokale (13)" in page
    chase = page.split("Do kontaktu")[1].split("Pozostałe lokale")[0]
    assert lokale[3]["telefon"] in chase and lokale[7]["telefon"] in chase and "Szklenie balkonu" in chase
    assert lokale[0]["telefon"] not in chase

    full = client.get(f"/projekty/{pid}?krok={step(pid, 'Gotowość balkonów')['id']}").text
    assert "Do kontaktu" not in full and full.count("<form class=\"akcje\"") == 15
