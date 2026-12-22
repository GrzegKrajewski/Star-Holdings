"""The email block with offers (inquiry, inbox, comparison, summary) and the pola block's offer choice
(APP_SPEC 6.7, 8.1, 9; acceptance checks 13-15).

The pure helpers (inquiry inputs, the comparison table, triage) run without a database. Tests marked
`db` use the database as it is (db_ready, no reset): each creates its own project and soft-deletes it
at the end. The AI and the mailbox are always faked, so no real AI call and no email ever leaves.
"""

from __future__ import annotations

import json
import re
from email.utils import parseaddr
import uuid
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app import money
from app.ai import actions
from app.bloki import oferty as P
from demo.make_documents import OUT_DIR, documents_data

DOCS = documents_data()
DEMO = DOCS["demo_project"]
CONTRACTOR = [d for d in DOCS["documents"] if d["kind"] == "oferta_wykonawca"]
INSPECTOR = [d for d in DOCS["documents"] if d["kind"] == "oferta_inspektor"]
REGISTER = {p: Decimal(v) for p, v in DEMO["m2_by_pion"].items()}
PAGES = ("firma", "nip", "data", "waznosc", "cena_m2_plyty", "razem_netto", "vat", "razem_brutto",
         "termin_realizacji", "gwarancja_lat", "uwagi")


def ai_offer(doc: dict[str, Any]) -> dict[str, Any]:
    """The APP_SPEC 8.3 fields as analiza_skrzynki would read them from the demo PDF."""
    contractor = doc["kind"] == "oferta_wykonawca"
    positions = [{"opis": p["opis"], "jm": p["jm"], "ilosc": str(p["ilosc"]),
                  "cena_jedn_netto": str(p["cena_jedn_netto"]), "pion": "" if p["pion"] is None else str(p["pion"]),
                  "strona": 1} for p in doc.get("positions", [])]
    data = {
        "firma": doc["company"], "nip": doc["nip"], "data": doc["date"].isoformat(),
        "waznosc": f"{doc['validity_days']} dni od daty sporządzenia",
        "pozycje": positions or [{"opis": "Nadzór inwestorski (ryczałt)", "jm": "usł.", "ilosc": "1",
                                  "cena_jedn_netto": str(doc["net"]), "pion": "", "strona": 1}],
        "cena_m2_plyty": str(doc["price_per_m2"]) if contractor else "",
        "razem_netto": str(doc["net"]), "vat": str(doc["vat"]), "razem_brutto": str(doc["gross"]),
        "termin_realizacji": f"{doc['completion_weeks']} tygodni od przekazania placu budowy" if contractor else "",
        "gwarancja_lat": doc.get("warranty_years", 0), "uwagi": "; ".join(doc.get("notes", [])),
        "strony": {k: 1 for k in PAGES},
    }
    return actions.Oferta.model_validate(data).model_dump(mode="json")


def offer_row(doc: dict[str, Any], oid: int) -> dict[str, Any]:
    return {"id": oid, "firma": doc["company"], "plik_id": None, "wybrana": False, "dane": ai_offer(doc),
            "waznosc_dni": None, "termin_tyg": None, "gwarancja_lat": None}


# ---------------------------------------------------------------- pure helpers

def test_track_decides_the_company_type() -> None:
    assert P.kontrahent_typ("Inspektor") == "inspektor nadzoru"
    assert P.kontrahent_typ("Wykonawca A") == "wykonawca"
    assert P.kontrahent_typ(None) == "wykonawca"


@pytest.mark.parametrize(("text", "start", "days"), [
    ("30 dni od daty sporządzenia", None, 30),
    ("1 dzień", None, 1),
    ("2 tygodnie", None, 14),
    ("2027-06-16", date(2027, 5, 17), 30),
    ("ważna do 16.06.2027", date(2027, 5, 17), 30),
    ("45", None, 45),
    ("do odwołania", None, None),
    ("", None, None),
])
def test_validity_in_days(text: str, start: date | None, days: int | None) -> None:
    assert P.parse_days(text, start) == days


@pytest.mark.parametrize(("text", "weeks"), [
    ("8 tygodni od przekazania placu budowy", 8), ("1 tydzień", 1), ("30 dni", 5), ("3 miesiące", None), (None, None),
])
def test_completion_in_weeks(text: str | None, weeks: int | None) -> None:
    assert P.parse_weeks(text) == weeks


def test_decimals_and_amounts_never_use_floats() -> None:
    assert P.dec("1234.50") == Decimal("1234.50")
    assert P.dec("1 234,50") == Decimal("1234.50")
    assert P.dec(0.1) is None and P.dec("") is None and P.dec("abc") is None
    assert P.amount(Decimal("51395")) == "51\u00a0395,00"
    assert P.signed(Decimal("1.2")) == "+1,20" and P.signed(Decimal("-0.5")) == "-0,50"


def test_share_must_be_a_percentage() -> None:
    assert P.parse_percent("45,5 %") == Decimal("45.5")
    assert P.parse_percent("") is None
    with pytest.raises(P.projects.ActionError):
        P.parse_percent("150")


def lokale() -> list[money.LokalArea]:
    return [money.LokalArea(lokal_id=lok["lokal_id"], pion=lok["pion"], m2=lok["m2"], numer=str(lok["numer_lokalu"]))
            for lok in DEMO["lokale"]]


def test_inquiry_inputs_come_from_the_register_without_personal_data() -> None:
    projekt = {"kod": "PRJ-LIP-2027-01", "nazwa": "Remont balkonów – WM Lipowa 14, piony 3–5",
               "wspolnota": "Wspólnota Mieszkaniowa Lipowa 14"}
    inputs = P.inquiry_inputs(projekt=projekt, adres="ul. Lipowa 14, 01-857 Warszawa", lokale=lokale(),
                              firmy=["Murex Remonty Sp. z o.o.", "Fasadex s.c."], tor="Wykonawca",
                              termin_ofert=date(2027, 5, 24), start_plan=date(2027, 7, 1))
    z = inputs["zakres"]
    assert z["piony"] == [3, 4, 5] and z["liczba_lokali"] == 15
    assert z["m2_razem"] == str(sum(REGISTER.values()))
    assert [(d["pion"], d["liczba_lokali"], d["m2"]) for d in z["piony_szczegoly"]] == \
        [(p, 5, str(REGISTER[p])) for p in (3, 4, 5)]
    assert [p["ilosc"] for p in z["pozycje"]] == [str(REGISTER[p]) for p in (3, 4, 5)]
    assert inputs["terminy"] == {"termin_ofert": "2027-05-24", "realizacja_od": "2027-07-01", "realizacja_do": ""}
    assert inputs["firmy"] == ["Murex Remonty Sp. z o.o.", "Fasadex s.c."]
    assert "@" not in json.dumps(inputs, ensure_ascii=False)
    insp = P.inquiry_inputs(projekt=projekt, adres="", lokale=lokale(), firmy=[], tor="Inspektor",
                            termin_ofert=date(2027, 5, 24), start_plan=None)
    assert insp["rodzaj_firm"] == "inspektor nadzoru" and insp["zakres"]["pozycje"][0]["jm"] == "usł."


def test_comparison_flags_the_off_register_pion_and_marks_the_cheapest() -> None:
    offers = [offer_row(d, i) for i, d in enumerate(CONTRACTOR, start=1)]
    cmp = P.compare_offers(offers, REGISTER)
    by_firm = {w["firma"]: w for w in cmp["wiersze"]}
    fasadex = by_firm["Fasadex s.c."]
    assert list(fasadex["rozbieznosci"]) == [4]
    assert fasadex["rozbieznosci"][4].roznica == Decimal("1.20")
    assert [x["firma"] for x in cmp["rozbieznosci"]] == ["Fasadex s.c."]
    assert cmp["najtansza"]["firma"] == "Fasadex s.c." and cmp["podstawa"] == "m2"
    assert [w["firma"] for w in cmp["wiersze"] if w["najtansza"]] == ["Fasadex s.c."]
    for doc in CONTRACTOR:
        w = by_firm[doc["company"]]
        assert (w["netto"], w["brutto"], w["cena_m2"]) == (doc["net"], doc["gross"], doc["price_per_m2"])
        assert w["m2"] == doc["m2_by_pion"]
        assert w["termin"] == f"{doc['completion_weeks']} tygodni"
    view = P.comparison_view(cmp)
    pion4 = next(r for r in view["piony"] if r["pion"] == 4)
    assert pion4["rozbieznosc"] and [c["roznica"] for c in pion4["komorki"]] == ["", "+1,20", ""]
    assert not next(r for r in view["piony"] if r["pion"] == 3)["rozbieznosc"]
    text = P.comparison_text(cmp)
    assert "Fasadex s.c. | 615,00" in text and "(+1,20)" in text
    assert "Najniższa cena za m² płyty: Fasadex s.c. (615,00 zł netto)." in text
    assert "Fasadex s.c.: pion 4 – oferta" in text


def test_inspector_offers_compare_by_net_without_piony() -> None:
    cmp = P.compare_offers([offer_row(d, i) for i, d in enumerate(INSPECTOR, start=1)], REGISTER)
    assert cmp["podstawa"] == "netto" and not cmp["pokaz_piony"] and not cmp["rozbieznosci"]
    cheapest = min(INSPECTOR, key=lambda d: d["net"])
    assert cmp["najtansza"]["firma"] == cheapest["company"]
    assert "Pion" not in P.comparison_text(cmp).splitlines()[0]


def test_summary_inputs_and_email() -> None:
    offers = [offer_row(d, i) for i, d in enumerate(CONTRACTOR, start=1)]
    cmp = P.compare_offers(offers, REGISTER)
    projekt = {"kod": "PRJ-X", "nazwa": "Remont balkonów – WM Lipowa 14, piony 3–5", "wspolnota": "WM Lipowa 14"}
    inputs = P.summary_inputs(projekt, "Wykonawca", offers, cmp)
    dumped = json.dumps(inputs, ensure_ascii=False)
    assert "@" not in dumped and all(d["nip"] not in dumped for d in CONTRACTOR)
    assert inputs["rozbieznosci"] == [{"firma": "Fasadex s.c.", "pion": 4, "m2_ewidencja": str(REGISTER[4]),
                                       "m2_oferta": str(REGISTER[4] + Decimal("1.20")), "roznica": "1.20"}]
    ai = {"podsumowanie": "Wpłynęły trzy oferty.", "najtansza_cena_m2": {"firma": "Fasadex s.c.", "cena_m2": "615.00"},
          "roznice_zakresu": ["Fasadex s.c. wycenia rusztowania osobno."], "braki": [], "ryzyka": ["Krótka gwarancja."]}
    body = P.summary_email(projekt["nazwa"], "Wykonawca", P.comparison_text(cmp), ai)
    assert body.startswith("Szanowni Państwo,")
    assert "Fasadex s.c. | 615,00" in body and "Wpłynęły trzy oferty." in body
    assert "Różnice w zakresie:\n- Fasadex s.c. wycenia rusztowania osobno." in body
    assert "Brakujące informacje" not in body and "Ryzyka:\n- Krótka gwarancja." in body
    assert body.rstrip().endswith("{podpis}")


def targets() -> list[dict[str, Any]]:
    return [{"krok_id": 13, "projekt_id": 1, "projekt_kod": "PRJ-A", "numer": "1.3", "nazwa": "Oferty – wykonawca",
             "tor": "Wykonawca"},
            {"krok_id": 16, "projekt_id": 1, "projekt_kod": "PRJ-A", "numer": "1.6", "nazwa": "Oferty – inspektor",
             "tor": "Inspektor"},
            {"krok_id": 23, "projekt_id": 2, "projekt_kod": "PRJ-B", "numer": "1.3", "nazwa": "Oferty – wykonawca",
             "tor": "Wykonawca"}]


def test_triage_proposals_resolve_to_open_offer_steps() -> None:
    t = targets()
    assert P.resolve_target({"projekt_kod": "PRJ-A", "krok_nr": "1.6"}, t)["krok_id"] == 16
    assert P.resolve_target({"projekt_kod": "PRJ-A", "krok_nr": "", "krok_nazwa": "oferty – wykonawca"}, t)["krok_id"] == 13
    assert P.resolve_target({"projekt_kod": "PRJ-B", "krok_nr": "9.9"}, t)["krok_id"] == 23   # the only one
    assert P.resolve_target({"projekt_kod": "PRJ-A", "krok_nr": "9.9"}, t) is None            # ambiguous
    assert P.resolve_target({"projekt_kod": "", "krok_nr": "1.3"}, t) is None
    emails = [{"id": 101}, {"id": 102}]
    out = P.apply_triage({"emaile": [{"indeks": 2, "projekt_kod": "PRJ-A", "krok_nr": "1.3", "rodzaj": "oferta"},
                                     {"indeks": 7, "projekt_kod": "PRJ-A", "krok_nr": "1.3"}]}, emails, t)
    assert list(out) == [102] and out[102]["krok_id"] == 13 and out[102]["projekt_id"] == 1


def test_triage_lists_only_projects_that_sent_inquiries() -> None:
    info = {1: {"kod": "PRJ-A", "nazwa": "A", "wspolnota": "W", "adres_budynku": "ul. X 1", "piony": [3, 4]},
            2: {"kod": "PRJ-B", "nazwa": "B", "wspolnota": "W", "adres_budynku": "ul. Y 2", "piony": [1]}}
    both = P.projects_for_triage(targets(), info, {})
    assert [p["kod"] for p in both] == ["PRJ-A", "PRJ-B"]
    assert [k["nr"] for k in both[0]["kroki"]] == ["1.3", "1.6"]
    asked = P.projects_for_triage(targets(), info, {2: [{"nazwa": "Fasadex s.c.", "email": "f@x"}]})
    assert [p["kod"] for p in asked] == ["PRJ-B"]


def test_triage_emails_send_pdfs_as_documents() -> None:
    pdf = (OUT_DIR / CONTRACTOR[0]["file"]).read_bytes()
    files = {5: {"id": 5, "nazwa": "oferta.pdf", "typ_mime": "application/pdf", "dane": pdf},
             6: {"id": 6, "nazwa": "logo.png", "typ_mime": "image/png", "dane": b"png"}}
    emails = [{"id": 1, "od": "Murex <m@x>", "temat": "Oferta", "tresc": "x" * 9000,
               "otrzymano": datetime(2027, 5, 17, 10, 5), "pliki": [5, 6]}]
    inputs, docs = P.triage_emails(emails, files)
    assert inputs == [{"indeks": 1, "od": "Murex <m@x>", "temat": "Oferta", "tresc": "x" * P.MAX_TRESC,
                       "otrzymano": "2027-05-17", "zalaczniki": ["oferta.pdf", "logo.png"]}]
    assert docs == [("oferta.pdf", pdf)]


def test_step_numbers_follow_the_project_view() -> None:
    steps = [{"id": 9, "projekt_id": 1, "etap_nr": 1, "kolejnosc": 30}, {"id": 4, "projekt_id": 1, "etap_nr": 1,
             "kolejnosc": 10}, {"id": 7, "projekt_id": 1, "etap_nr": 2, "kolejnosc": 10}]
    assert P.step_numbers(steps) == {4: "1.1", 9: "1.2", 7: "2.1"}


# ---------------------------------------------------------------- database

class FakeAI:
    """Stands in for app.ai.client.run and records every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], list[tuple[str, bytes]]]] = []
        self.answers: dict[str, Any] = {}
        self.fail: set[str] = set()

    def __call__(self, action: str, inputs: dict[str, Any], *, documents: Any = (), **_: Any) -> Any:
        from app.ai import client as ai_client

        docs = list(documents)
        self.calls.append((action, inputs, docs))
        if action in self.fail:
            return ai_client._fallback(actions.get(action), "test", "test: AI off")
        answer = self.answers[action]
        data = answer(inputs, docs) if callable(answer) else answer
        data = actions.get(action).output.model_validate(data).model_dump(mode="json")
        return ai_client.AIResult(ok=True, action=action, data=data, key="test", model="test-model")

    def last(self, action: str) -> dict[str, Any]:
        return next(inputs for a, inputs, _ in reversed(self.calls) if a == action)


@pytest.fixture
def fake_ai(monkeypatch: pytest.MonkeyPatch) -> FakeAI:
    from app.ai import client as ai_client

    fake = FakeAI()
    monkeypatch.setattr(ai_client, "run", fake)
    return fake


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """app.mail.send recorded, never sent; the allowlist accepts the demo inbox's plus-addresses."""
    from app import db, mail

    sent: list[dict[str, Any]] = []

    def send(to: Any, subject: str, body: str, *, bcc: Any = (), attachments: Any = ()) -> mail.Sent:
        sent.append({"to": list(to) if not isinstance(to, str) else [to], "subject": subject, "body": body,
                     "bcc": list(bcc)})
        return mail.Sent(f"<test-{len(sent)}@example>", mail.CHANNEL_SMTP)

    base = db.row("SELECT email FROM crm.kontrahent ORDER BY id LIMIT 1")["email"]
    local, domain = base.split("+")[0], base.split("@")[1]
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", rf"{re.escape(local)}(\+[A-Za-z0-9._-]+)?@{re.escape(domain)}")
    monkeypatch.setenv("GMAIL_ADDRESS", f"{local}@{domain}")
    monkeypatch.setattr(mail, "send", send)
    monkeypatch.setattr(mail, "fetch_unread", lambda: pytest.fail("fetch_unread was not faked in this test"))
    return sent


@pytest.fixture
def project(db_ready: None) -> Iterator[dict[str, Any]]:
    """A fresh project from the preset z inspektorem; soft-deleted afterwards so the demo never sees it."""
    from app import db, events, projects

    bolek = db.row("SELECT id FROM app.uzytkownik WHERE login = 'bolek'")["id"]
    pid = projects.create_project("bolek", wspolnota_id=1, budynek_id=1, piony=[3, 4, 5], owner_id=bolek,
                                  start_plan=date(2027, 7, 1), szablon="remont_z_inspektorem")
    # The inspector track of the template is gathered by hand; this test project also asks inspectors by email.
    projects.add_step("bolek", pid, 1, "Zapytaj inspektorów e-mailem", tor="Inspektor",
                      bloki={"email": {"do": "wykonawcy", "szkic_ai": "zapytanie_ofertowe", "odpowiedzi": "oferty"}})
    steps = {s["nr"] if s["nr"] != "+" else "insp": s for s in db.rows(
        "SELECT * FROM app.krok_projektu WHERE projekt_id = %s AND usunieto IS NULL", (pid,))}
    p = db.row("SELECT * FROM app.projekt WHERE id = %s", (pid,))
    yield {"id": pid, "kod": p["kod"], "nazwa": p["nazwa"], "kroki": steps}
    with db.tx("bolek", "Test: sprzątanie") as conn:
        conn.execute("UPDATE app.projekt SET usunieto = %s, usunal = 'test' WHERE id = %s", (events.demo_now(conn), pid))
        events.log_event(conn, pid, "projekt_usuniety", "bolek", dane={"test": True})


@pytest.fixture
def client(db_ready: None) -> Any:
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    assert c.post("/login", data={"login": "Bolek", "haslo": "123"}, follow_redirects=False).status_code == 303
    return c


def page(client: Any, project: dict[str, Any], nr: str) -> str:
    r = client.get(f"/projekty/{project['id']}?krok={project['kroki'][nr]['id']}")
    assert r.status_code == 200
    assert "Blok niedostępny" not in r.text
    return r.text


def step_status(kid: int) -> str:
    from app import db

    return db.row("SELECT status FROM app.krok_projektu WHERE id = %s", (kid,))["status"]


def events_of(kid: int, typ: str) -> list[dict[str, Any]]:
    from app import db

    return db.rows("SELECT * FROM app.zdarzenie WHERE krok = %s AND typ = %s ORDER BY id", (str(kid), typ))


INQUIRY = {"temat": "Zapytanie ofertowe – remont balkonów, Lipowa 14, piony 3–5",
           "tresc": "Szanowni Państwo,\n\nzapraszamy do złożenia oferty.\nDo wiadomości: {osoba_kontaktowa}, {firma}.\n\n"
                    "Z poważaniem\n{podpis}"}


# Check 13
@pytest.mark.db
def test_inquiry_draft_is_sent_to_each_company_and_refused_outside_the_allowlist(
        client: Any, project: dict[str, Any], fake_ai: FakeAI, outbox: list[dict[str, Any]],
        monkeypatch: pytest.MonkeyPatch) -> None:
    from app import db, drafts, events

    kid = project["kroki"]["1.2"]["id"]
    text = page(client, project, "1.2")
    assert "Przygotuj szkic" in text and "Murex Remonty Sp. z o.o." in text and "Inspekt-Bud" not in text
    firms = db.rows("SELECT id, nazwa, email, osoba_kontaktowa FROM crm.kontrahent WHERE typ = 'wykonawca' "
                    "ORDER BY id LIMIT 3")
    fake_ai.answers["zapytanie_ofertowe"] = INQUIRY
    r = client.post(f"/bloki/{kid}/email/przygotuj", data={"firmy": [f["id"] for f in firms]},
                    follow_redirects=True)
    assert r.status_code == 200 and "Szkic AI" in r.text
    assert all(f["email"] in r.text for f in firms)

    inputs = fake_ai.last("zapytanie_ofertowe")
    with db.connection() as conn:
        today = events.demo_today(conn)
    assert inputs["zakres"]["piony"] == [3, 4, 5] and inputs["zakres"]["liczba_lokali"] == 15
    assert inputs["zakres"]["m2_razem"] == str(sum(REGISTER.values()))
    assert inputs["terminy"]["termin_ofert"] == (today + timedelta(days=7)).isoformat()
    assert inputs["terminy"]["realizacja_od"] == "2027-07-01"
    assert inputs["firmy"] == [f["nazwa"] for f in firms]
    dumped = json.dumps(inputs, ensure_ascii=False)
    assert "@" not in dumped and not any(f["osoba_kontaktowa"] in dumped for f in firms)

    draft = drafts.latest(kid, "zapytanie_ofertowe")
    assert draft["zalaczniki"]["kontrahenci"] == [f["id"] for f in firms]
    r = client.post(f"/bloki/{kid}/email/szkic", data={"wiadomosc_id": draft["id"], "decyzja": "wyslij",
                                                       "temat": draft["temat"], "tresc": draft["tresc_szkic"]},
                    follow_redirects=True)
    assert "Wysłano (3): " + ", ".join(f["nazwa"] for f in firms) in r.text
    assert [[parseaddr(t)[1] for t in m["to"]] for m in outbox] == [[f["email"]] for f in firms]
    assert all(m["to"][0].startswith(f'"{f["nazwa"]} (') for m, f in zip(outbox, firms, strict=True))
    for message, firm in zip(outbox, firms, strict=True):
        assert firm["osoba_kontaktowa"] in message["body"] and firm["nazwa"] in message["body"]
        assert "{podpis}" not in message["body"] and "Bolek" in message["body"]
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (draft["id"],))["status"] == "przekazana"
    assert events_of(kid, "email_wyslany") and step_status(kid) == "w_toku"
    assert "Wysłano: " + draft["temat"] in r.text

    # A recipient outside ALLOWED_EMAIL_PATTERN refuses the whole send.
    client.post(f"/bloki/{kid}/email/przygotuj", data={"firmy": [firms[0]["id"]]})
    second = drafts.latest(kid, "zapytanie_ofertowe")
    assert second["id"] != draft["id"]
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", r"nikt@example\.com")
    outbox.clear()
    r = client.post(f"/bloki/{kid}/email/szkic", data={"wiadomosc_id": second["id"], "decyzja": "wyslij",
                                                       "temat": second["temat"], "tresc": second["tresc_szkic"]},
                    follow_redirects=True)
    assert "nie jest dozwolony" in r.text and outbox == []
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (second["id"],))["status"] == "szkic"
    client.post(f"/bloki/{kid}/email/szkic", data={"wiadomosc_id": second["id"], "decyzja": "odrzuc"})
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (second["id"],))["status"] == "anulowana"


@pytest.mark.db
def test_inquiry_falls_back_to_the_template_and_inspectors_get_their_own_list(
        client: Any, project: dict[str, Any], fake_ai: FakeAI, outbox: list[dict[str, Any]]) -> None:
    from app import db

    kid = project["kroki"]["insp"]["id"]
    text = page(client, project, "insp")
    assert "Inspektorzy nadzoru" in text and "Inspekt-Bud Jan Wrona" in text and "Murex" not in text
    inspectors = db.rows("SELECT id FROM crm.kontrahent WHERE typ = 'inspektor nadzoru' ORDER BY id")
    fake_ai.fail.add("zapytanie_ofertowe")
    r = client.post(f"/bloki/{kid}/email/przygotuj", data={"firmy": [k["id"] for k in inspectors]},
                    follow_redirects=True)
    assert "AI niedostępne – użyj szablonu" in r.text and "Szablon" in r.text
    assert fake_ai.last("zapytanie_ofertowe")["rodzaj_firm"] == "inspektor nadzoru"
    r = client.post(f"/bloki/{kid}/email/przygotuj", data={}, follow_redirects=True)
    assert "Najpierw wyślij albo odrzuć obecny szkic." in r.text            # one open draft per step
    from app import drafts
    client.post(f"/bloki/{kid}/email/szkic", data={"wiadomosc_id": drafts.latest(kid)["id"], "decyzja": "odrzuc"})
    r = client.post(f"/bloki/{kid}/email/przygotuj", data={}, follow_redirects=True)
    assert "Wybierz co najmniej jedną firmę." in r.text and outbox == []


def offer_email(doc: dict[str, Any], marker: str, sender: str | None = None, pdf: bool = True) -> Any:
    from app import db, mail
    from demo.inject_offers import build_offer_email

    email = sender or db.row("SELECT email FROM crm.kontrahent WHERE id = %s", (doc["kontrahent_id"],))["email"]
    entry = {**doc, "sender_email": email,
             "subject": f"{doc.get('subject') or 'Oferta ' + doc['number']} [{marker}]"}
    msg = build_offer_email(entry, (OUT_DIR / doc["file"]).read_bytes(), "skrzynka@example.com", "Jan Test", "+48 1")
    if not pdf:
        msg = msg.get_body(preferencelist=("plain",)) or msg
        msg["Subject"] = entry["subject"]
        msg["From"] = sender or email
        msg["Message-ID"] = f"<{uuid.uuid4().hex}@test>"
    return mail.parse_message(msg.as_bytes())


@pytest.fixture
def marker(project: dict[str, Any]) -> Iterator[str]:
    """A tag in the subject of this test's emails; leftovers are ignored so the shared inbox stays clean."""
    from app import db

    tag = f"test-{uuid.uuid4().hex[:8]}"
    yield tag
    for e in db.rows("SELECT id FROM app.email_przychodzacy WHERE status = 'nowy' AND temat LIKE %s", (f"%[{tag}]%",)):
        P.ignore_email("bolek", e["id"], project["id"], project["kroki"]["1.2"]["id"])


def triage_answer(project: dict[str, Any], marker: str) -> Any:
    def answer(inputs: dict[str, Any], docs: list[tuple[str, bytes]]) -> dict[str, Any]:
        by_file = {d["file"]: d for d in CONTRACTOR + INSPECTOR}
        items = []
        for e in inputs["emaile"]:
            if f"[{marker}]" not in e["temat"]:
                continue                                  # leave other emails in the shared inbox alone
            doc = next((by_file[z] for z in e["zalaczniki"] if z in by_file), None)
            if doc is None:
                items.append({"indeks": e["indeks"], "projekt_kod": "", "krok_nr": "", "krok_nazwa": "",
                              "rodzaj": "inne", "firma": "", "uzasadnienie": "Brak oferty.", "oferta": None})
            elif doc["kind"] == "oferta_wykonawca":
                step = project["kroki"]["1.2"]
                items.append({"indeks": e["indeks"], "projekt_kod": project["kod"], "krok_nr": "1.2",
                              "krok_nazwa": step["nazwa"], "rodzaj": "oferta", "firma": doc["company"],
                              "uzasadnienie": "Odpowiedź na zapytanie ofertowe.", "oferta": ai_offer(doc)})
            else:                                         # no project: the person corrects it (Popraw)
                items.append({"indeks": e["indeks"], "projekt_kod": "", "krok_nr": "", "krok_nazwa": "",
                              "rodzaj": "oferta", "firma": doc["company"], "uzasadnienie": "Oferta inspektora.",
                              "oferta": ai_offer(doc)})
        return {"emaile": items}
    return answer


SUMMARY = {"podsumowanie": "Wpłynęły trzy oferty. TEST-PODSUMOWANIE",
           "najtansza_cena_m2": {"firma": "Fasadex s.c.", "cena_m2": "615.00"},
           "roznice_zakresu": ["Fasadex s.c. wycenia rusztowania osobno."], "braki": [],
           "ryzyka": ["Fasadex s.c.: powierzchnia pionu 4 inna niż w ewidencji."]}


# Checks 14 and 15
@pytest.mark.db
def test_inbox_triage_assigns_the_three_offers_and_the_summary_goes_to_the_zarzad(
        client: Any, project: dict[str, Any], fake_ai: FakeAI, outbox: list[dict[str, Any]], marker: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    from app import db, drafts, mail

    kid, k13 = project["kroki"]["1.2"]["id"], project["kroki"]["1.3"]["id"]
    own_address = mail.status()["address"]   # the outbox fixture set GMAIL_ADDRESS
    incoming = [offer_email(d, marker) for d in CONTRACTOR]
    incoming.append(offer_email(CONTRACTOR[0], marker, sender=own_address, pdf=False))   # our own sent mail
    monkeypatch.setattr(mail, "fetch_unread", lambda: list(incoming))

    r = client.post(f"/bloki/{kid}/email/skrzynka", follow_redirects=True)
    assert "Nowe wiadomości: 3." in r.text
    mine = db.rows("SELECT * FROM app.email_przychodzacy WHERE temat LIKE %s ORDER BY id", (f"%[{marker}]%",))
    assert len(mine) == 3 and all(e["status"] == "nowy" and len(e["pliki"]) == 1 for e in mine)
    assert all(d["company"] in r.text for d in CONTRACTOR)

    fake_ai.answers["analiza_skrzynki"] = triage_answer(project, marker)
    r = client.post(f"/bloki/{kid}/email/analizuj", follow_redirects=True)
    assert "Przeanalizowano wiadomości" in r.text
    _, inputs, docs = next(c for c in reversed(fake_ai.calls) if c[0] == "analiza_skrzynki")
    assert {d["file"] for d in CONTRACTOR} <= {name for name, _ in docs}
    assert all("otrzymano" in e and "@" in e["od"] for e in inputs["emaile"])
    mine = db.rows("SELECT * FROM app.email_przychodzacy WHERE temat LIKE %s ORDER BY id", (f"%[{marker}]%",))
    assert all(e["klasyfikacja"]["krok_id"] == kid and e["klasyfikacja"]["projekt_id"] == project["id"] for e in mine)
    assert f"{project['kod']} · 1.2" in r.text and "Przypisz" in r.text

    for e in mine:
        r = client.post(f"/bloki/{kid}/email/przypisz", data={"email_id": e["id"]}, follow_redirects=True)
        assert "Przypisano ofertę" in r.text
    r = client.post(f"/bloki/{kid}/email/przypisz", data={"email_id": mine[0]["id"]}, follow_redirects=True)
    assert "już przypisana" in r.text

    offers = db.rows("SELECT o.*, k.nazwa FROM app.oferta o JOIN crm.kontrahent k ON k.id = o.kontrahent_id "
                     "WHERE o.projekt_id = %s ORDER BY o.id", (project["id"],))
    assert [o["kontrahent_id"] for o in offers] == [d["kontrahent_id"] for d in CONTRACTOR]
    for o, doc in zip(offers, CONTRACTOR, strict=True):
        assert o["status"] == "wpisana" and o["tor"] == "Wykonawca" and o["data"] == doc["date"]
        assert (o["waznosc_dni"], o["termin_tyg"], o["gwarancja_lat"]) == \
            (doc["validity_days"], doc["completion_weeks"], doc["warranty_years"])
        assert Decimal(o["dane"]["cena_m2_plyty"]) == doc["price_per_m2"] and o["dane"]["strony"]["razem_netto"] == 1
        assert o["email_id"] in [e["id"] for e in mine]
        f = db.row("SELECT projekt_id, krok, nazwa FROM app.plik WHERE id = %s", (o["plik_id"],))
        assert (f["projekt_id"], f["krok"], f["nazwa"]) == (project["id"], str(kid), doc["file"])
        lines = db.rows("SELECT * FROM app.oferta_pozycja WHERE oferta_id = %s ORDER BY lp", (o["id"],))
        assert [(x["ilosc_w_ofercie"], x["cena_jedn_netto"]) for x in lines] == \
            [(p["ilosc"], p["cena_jedn_netto"]) for p in doc["positions"]]
    assert all(e["status"] == "przypisany" for e in db.rows(
        "SELECT status FROM app.email_przychodzacy WHERE temat LIKE %s", (f"%[{marker}]%",)))
    assert len(events_of(kid, "oferta_przypisana")) == 3 and step_status(kid) == "w_toku"

    text = page(client, project, "1.2")
    assert "Porównanie ofert" in text and 'class="flaga"' in text and "(+1,20)" in text
    assert "najtańsza za m²" in text and "Najniższa cena za m² płyty: Fasadex s.c. (615,00 zł netto)." in text

    fake_ai.answers["podsumowanie_ofert"] = SUMMARY
    r = client.post(f"/bloki/{k13}/email/przygotuj", follow_redirects=True)
    assert "Szkic AI" in r.text and "TEST-PODSUMOWANIE" in r.text
    inputs = fake_ai.last("podsumowanie_ofert")
    assert inputs["tor"] == "Wykonawca" and [x["pion"] for x in inputs["rozbieznosci"]] == [4]
    assert "@" not in json.dumps(inputs, ensure_ascii=False)
    draft = drafts.latest(k13, "podsumowanie_ofert")
    assert draft["temat"] == f"Porównanie ofert – {project['nazwa']}"
    assert "Fasadex s.c. | 615,00" in draft["tresc_szkic"] and "TEST-PODSUMOWANIE" in draft["tresc_szkic"]
    zarzad = [a for a, _ in drafts.zarzad_recipients(1)]
    assert zarzad and all(a in r.text for a in zarzad)
    r = client.post(f"/bloki/{k13}/email/szkic", data={"wiadomosc_id": draft["id"], "decyzja": "wyslij",
                                                       "temat": draft["temat"], "tresc": draft["tresc_szkic"]},
                    follow_redirects=True)
    assert f"Wysłano ({len(zarzad)}): " in r.text
    assert [[parseaddr(t)[1] for t in m["to"]] for m in outbox] == [[a] for a in zarzad]
    assert all("zarządu, WM Lipowa 14)" in m["to"][0] for m in outbox)
    assert all(m["subject"] == draft["temat"] and "Fasadex s.c." in m["body"] for m in outbox)
    assert db.row("SELECT status FROM app.wiadomosc WHERE id = %s", (draft["id"],))["status"] == "przekazana"


@pytest.mark.db
def test_simulated_mailbox_records_the_send_and_receives_the_demo_offers(
        client: Any, project: dict[str, Any], fake_ai: FakeAI, monkeypatch: pytest.MonkeyPatch) -> None:
    """Opcje → Poczta: Skrzynka demo. Wyślij is recorded with channel "demo" and no connection;
    Sprawdź skrzynkę receives the three demo offers from local files, once per round."""
    from app import db, drafts, mail

    def no_network(*_a: Any, **_k: Any) -> None:
        raise AssertionError("the simulated mailbox must not open a connection")

    monkeypatch.setattr(mail, "mode", lambda: mail.MODE_DEMO)
    for module, name in ((mail.smtplib, "SMTP_SSL"), (mail.smtplib, "SMTP"), (mail.imaplib, "IMAP4_SSL")):
        monkeypatch.setattr(module, name, no_network)
    base = db.row("SELECT email FROM crm.kontrahent ORDER BY id LIMIT 1")["email"]
    local, domain = base.split("+")[0], base.split("@")[1]
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", rf"{re.escape(local)}(\+[A-Za-z0-9._-]+)?@{re.escape(domain)}")
    monkeypatch.setenv("GMAIL_ADDRESS", f"{local}@{domain}")

    kid = project["kroki"]["1.2"]["id"]
    firms = db.rows("SELECT id, nazwa FROM crm.kontrahent WHERE typ = 'wykonawca' ORDER BY id LIMIT 3")
    fake_ai.answers["zapytanie_ofertowe"] = INQUIRY
    client.post(f"/bloki/{kid}/email/przygotuj", data={"firmy": [f["id"] for f in firms]})
    draft = drafts.latest(kid, "zapytanie_ofertowe")
    r = client.post(f"/bloki/{kid}/email/szkic", data={"wiadomosc_id": draft["id"], "decyzja": "wyslij",
                                                       "temat": draft["temat"], "tresc": draft["tresc_szkic"]},
                    follow_redirects=True)
    assert "Wysłano (3): " in r.text
    w = db.row("SELECT status, tryb FROM app.wiadomosc WHERE id = %s", (draft["id"],))
    assert (w["status"], w["tryb"]) == ("przekazana", "demo")
    assert events_of(kid, "email_wyslany")[-1]["dane"]["kanal"] == "demo"
    assert "E-mail wysłany (3 adresatów, skrzynka demo, bez sieci)" in page(client, project, "1.2")

    with db.tx("bolek", "Test: nowa runda skrzynki demo") as conn:   # offers no other run has read
        runda = mail.demo_new_round(conn)
    ids = [f"<oferta{i}.runda{runda}@skrzynka-demo>" for i in (1, 2, 3)]
    try:
        r = client.post(f"/bloki/{kid}/email/skrzynka", follow_redirects=True)
        assert "Nowe wiadomości: 3." in r.text
        stored = db.rows("SELECT * FROM app.email_przychodzacy WHERE message_id = ANY(%s) ORDER BY id", (ids,))
        assert [e["message_id"] for e in stored] == ids
        assert all(e["status"] == "nowy" and len(e["pliki"]) == 1 for e in stored)
        assert events_of(kid, "skrzynka_sprawdzona")[-1]["dane"]["kanal"] == "demo"
        r = client.post(f"/bloki/{kid}/email/skrzynka", follow_redirects=True)
        assert "Nowe wiadomości: 0." in r.text
    finally:   # leave the shared demo with three unread offers and no stray emails
        for e in db.rows("SELECT id FROM app.email_przychodzacy WHERE message_id = ANY(%s) AND status = 'nowy'",
                         (ids,)):
            P.ignore_email("bolek", e["id"], project["id"], kid)
        with db.tx("bolek", "Test: nowa runda skrzynki demo") as conn:
            mail.demo_new_round(conn)


@pytest.mark.db
def test_popraw_ignoruj_and_an_unknown_sender(
        client: Any, project: dict[str, Any], fake_ai: FakeAI, outbox: list[dict[str, Any]], marker: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    from app import db, mail

    k13, k16 = project["kroki"]["1.2"]["id"], project["kroki"]["insp"]["id"]
    incoming = [offer_email(INSPECTOR[0], marker),
                offer_email(CONTRACTOR[0], marker, sender="nieznany@example.com", pdf=False)]
    monkeypatch.setattr(mail, "fetch_unread", lambda: list(incoming))
    client.post(f"/bloki/{k16}/email/skrzynka")
    fake_ai.answers["analiza_skrzynki"] = triage_answer(project, marker)
    client.post(f"/bloki/{k16}/email/analizuj")
    inspector, stranger = db.rows("SELECT * FROM app.email_przychodzacy WHERE temat LIKE %s ORDER BY id",
                                  (f"%[{marker}]%",))
    assert inspector["klasyfikacja"]["krok_id"] is None

    r = client.post(f"/bloki/{k16}/email/przypisz", data={"email_id": inspector["id"]}, follow_redirects=True)
    assert "Popraw" in r.text and "Wybierz projekt i krok" in r.text
    r = client.post(f"/bloki/{k16}/email/przypisz", data={"email_id": inspector["id"], "krok_id": k16},
                    follow_redirects=True)
    assert "Przypisano ofertę" in r.text
    offer = db.row("SELECT * FROM app.oferta WHERE email_id = %s", (inspector["id"],))
    assert offer["tor"] == "Inspektor" and offer["kontrahent_id"] == INSPECTOR[0]["kontrahent_id"]
    assert events_of(k16, "oferta_przypisana")[-1]["dane"]["poprawiono"] is True
    text = page(client, project, "insp")
    assert "najtańsza netto" in text and INSPECTOR[0]["company"] in text

    r = client.post(f"/bloki/{k13}/email/przypisz", data={"email_id": stranger["id"], "krok_id": k13},
                    follow_redirects=True)
    assert "Nie rozpoznano firmy" in r.text
    r = client.post(f"/bloki/{k13}/email/ignoruj", data={"email_id": stranger["id"]}, follow_redirects=True)
    assert "Wiadomość zignorowana." in r.text
    assert db.row("SELECT status FROM app.email_przychodzacy WHERE id = %s", (stranger["id"],))["status"] == "zignorowany"
    assert events_of(k13, "email_zignorowany")


@pytest.mark.db
def test_inbox_says_when_mail_is_not_configured(client: Any, project: dict[str, Any],
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    from app import mail

    def not_configured() -> list[Any]:
        raise mail.MailNotConfigured("Brak GMAIL_ADDRESS lub GMAIL_APP_PASSWORD: test.")

    monkeypatch.setattr(mail, "fetch_unread", not_configured)
    kid = project["kroki"]["1.2"]["id"]
    r = client.post(f"/bloki/{kid}/email/skrzynka", follow_redirects=True)
    assert "Brak GMAIL_ADDRESS lub GMAIL_APP_PASSWORD: test." in r.text


@pytest.mark.db
def test_fields_of_1_1_record_the_resolution_on_the_step_and_the_project(client: Any, project: dict[str, Any]) -> None:
    from app import db

    kid = project["kroki"]["1.1"]["id"]
    text = page(client, project, "1.1")
    assert "Numer uchwały" in text and 'name="udzial_wlascicieli" value="50"' in text   # from the template
    r = client.post(f"/bloki/{kid}/pola", data={"uchwala_nr": "7/2027", "uchwala_data": "2027-05-12",
                                                "udzial_wlascicieli": "45,5", "budzet_netto": "85 000"},
                    follow_redirects=True)
    assert "Zapisano: Numer uchwały, Data uchwały, Udział właścicieli w kosztach, Budżet z planu (netto)." in r.text
    p = db.row("SELECT uchwala_nr, uchwala_data, udzial_wlascicieli_proc, budzet_plan FROM app.projekt WHERE id = %s",
               (project["id"],))
    assert (p["uchwala_nr"], p["uchwala_data"], p["udzial_wlascicieli_proc"], p["budzet_plan"]) == \
        ("7/2027", date(2027, 5, 12), Decimal("45.50"), Decimal("85000.00"))
    dane = db.row("SELECT dane FROM app.krok_projektu WHERE id = %s", (kid,))["dane"]
    assert dane == {"uchwala_nr": "7/2027", "uchwala_data": "2027-05-12", "udzial_wlascicieli": "45.5",
                    "budzet_netto": "85000.00"}
    assert events_of(kid, "pola_zapisane")[-1]["dane"]["pola"][0] == "Numer uchwały"
    assert step_status(kid) == "w_toku" and 'value="85000,00"' in r.text
    r = client.post(f"/bloki/{kid}/pola", data={"uchwala_nr": "7/2027", "udzial_wlascicieli": "150"},
                    follow_redirects=True)
    assert "od 0 do 100%" in r.text
    assert db.row("SELECT udzial_wlascicieli_proc AS u FROM app.projekt WHERE id = %s", (project["id"],))["u"] == \
        Decimal("45.50")


@pytest.mark.db
def test_decision_on_a_track_keeps_exactly_one_chosen_offer(client: Any, project: dict[str, Any]) -> None:
    from psycopg.types.json import Jsonb

    from app import db, events

    pid, kid = project["id"], project["kroki"]["1.4"]["id"]
    with db.tx("bolek", "Test: oferty") as conn:
        ids = [conn.execute("INSERT INTO app.oferta (projekt_id, kontrahent_id, status, tor, dane) "
                            "VALUES (%s, %s, 'wpisana', %s, %s) RETURNING id",
                            (pid, d["kontrahent_id"], tor, Jsonb(ai_offer(d)))).fetchone()["id"]
               for d, tor in ((CONTRACTOR[0], "Wykonawca"), (CONTRACTOR[1], "Wykonawca"), (INSPECTOR[0], "Inspektor"))]
        events.log_event(conn, pid, "oferta_przypisana", "bolek", dane={"test": True})
    text = page(client, project, "1.4")
    assert "Murex Remonty Sp. z o.o." in text and INSPECTOR[0]["company"] not in text and "Wybrana oferta" in text

    def chosen() -> list[int]:
        return [r["id"] for r in db.rows("SELECT id FROM app.oferta WHERE projekt_id = %s AND wybrana ORDER BY id", (pid,))]

    r = client.post(f"/bloki/{kid}/pola", data={"oferta": ids[0], "data_decyzji": "2027-05-20"}, follow_redirects=True)
    assert "Zapisano: Wybrana oferta, Data decyzji." in r.text and chosen() == [ids[0]]
    client.post(f"/bloki/{kid}/pola", data={"oferta": ids[1], "data_decyzji": "2027-05-20"})
    assert chosen() == [ids[1]]
    r = client.post(f"/bloki/{kid}/pola", data={"oferta": ids[2]}, follow_redirects=True)
    assert "nie należy do tego toru" in r.text and chosen() == [ids[1]]
    assert len(events_of(kid, "oferta_wybrana")) == 2 and step_status(kid) == "w_toku"
    assert f'value="{ids[1]}" id="o-{ids[1]}" checked' in page(client, project, "1.4")
