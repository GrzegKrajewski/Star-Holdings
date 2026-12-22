"""Start, Dane, Opcje and Instrukcja (APP_SPEC 5.1, 5.4-5.6; checks 2, 12, 19, 20).

Tests without the `db` mark need no database. Database tests use `db_ready` (no reset). Writes that
would change shared state (settings, the inbox, the reset) run through a db.tx that rolls back, and
no test ever sends a real email or resets the database.
"""

from __future__ import annotations

import html
import re
import sys
import types
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import auth, db, events, mail, money, projects, routes_pages, web
from app.main import app
from app.routes_pages import render_markdown

# --- the Markdown renderer (pure) -------------------------------------------------------------


def test_markdown_headings_paragraphs_and_inline() -> None:
    out = render_markdown("# Tytuł\n\nPierwsza linia\ndruga linia z **pogrubieniem** i `kodem`.\n\n## Sekcja\n### Pod")
    assert "<h1>Tytuł</h1>" in out
    assert "<p>Pierwsza linia druga linia z <strong>pogrubieniem</strong> i <code>kodem</code>.</p>" in out
    assert "<h2>Sekcja</h2>" in out and "<h3>Pod</h3>" in out


def test_markdown_lists() -> None:
    out = render_markdown("- jeden\n- **dwa**\n\n1. pierwszy\n2. drugi\n   ciąg dalszy\n\n3. trzy")
    assert "<ul><li>jeden</li><li><strong>dwa</strong></li></ul>" in out
    assert "<ol><li>pierwszy</li><li>drugi ciąg dalszy</li></ol>" in out
    assert '<ol start="3"><li>trzy</li></ol>' in out


def test_markdown_escapes_html() -> None:
    out = render_markdown('<script>alert("x")</script>\n\n- <b>&</b>\n\n`<i>` **<u>**')
    assert "<script>" not in out and "<b>" not in out and "<i>" not in out and "<u>" not in out
    assert "&lt;script&gt;" in out and "<code>&lt;i&gt;</code>" in out and "<strong>&lt;u&gt;</strong>" in out


def test_like_pattern_treats_the_query_literally() -> None:
    assert routes_pages._like("50%_a\\") == "%50\\%\\_a\\\\%"


def test_instrukcja_file_is_polish_and_covers_the_spec() -> None:
    text = routes_pages.INSTRUKCJA.read_text(encoding="utf-8")
    for part in ("## Jak płynie projekt", "## Statusy", "## Zasady AI", "Najpierw pamięć", "czterech oczu",
                 "## Scenariusz demo", "Przekaż do księgowości", "Skrzynka demo (bez sieci)"):
        assert part in text


# --- routes without a database ------------------------------------------------------------------


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(auth, "authenticate", lambda login, haslo: auth.User(id=2, login="bolek", name="Bolek"))
    c = TestClient(app)
    assert c.post("/login", data={"login": "bolek", "haslo": "123"}, follow_redirects=False).status_code == 303
    return c


def test_instrukcja_renders(fake_client: TestClient) -> None:
    r = fake_client.get("/instrukcja")
    assert r.status_code == 200
    assert "<h1>Instrukcja</h1>" in r.text and "<h2>Scenariusz demo</h2>" in r.text
    assert '<a href="/instrukcja" class="active" aria-current="page">Instrukcja</a>' in r.text
    assert r.text.count("<ol>") >= 2  # the six stages and the demo script


def test_dane_without_a_query_needs_no_database(fake_client: TestClient) -> None:
    r = fake_client.get("/dane")
    assert r.status_code == 200 and 'name="q"' in r.text and "Szukaj" in r.text
    assert "<title>Dane · Star Holdings</title>" in r.text
    assert 'hx-get="/dane/wyniki"' in r.text and 'hx-target="#wyniki"' in r.text and 'id="wyniki"' in r.text


def test_dane_asks_for_two_characters(fake_client: TestClient) -> None:
    r = fake_client.get("/dane", params={"q": "a"})
    assert "Wpisz co najmniej 2 znaki." in r.text


def test_dane_results_partial_has_no_layout(fake_client: TestClient) -> None:
    r = fake_client.get("/dane/wyniki", params={"q": "a"})
    assert r.status_code == 200 and r.text.strip() == '<p class="szary">Wpisz co najmniej 2 znaki.</p>'
    assert fake_client.get("/dane/wyniki", params={"q": " "}).text.strip() == ""


def test_mcp_status_reads_the_module(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("app.mcp_server")
    status = {"wlaczony": True, "adres": "/mcp", "narzedzia": ["szukaj_danych"]}
    fake.status = lambda: status  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app.mcp_server", fake)
    assert routes_pages.mcp_status() == status


def test_mcp_status_is_none_without_the_module(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "app.mcp_server", None)  # import raises ImportError
    assert routes_pages.mcp_status() is None


def a_step(sid: int, owner: int, termin: date | None, *, dzialanie: bool = True, late: int = 0) -> dict[str, Any]:
    return {"id": sid, "wlasciciel_id": owner, "termin": termin, "dzialanie": dzialanie, "projekt": "P",
            "etap_nr": 1, "kolejnosc": sid, "po_terminie": late > 0, "dni_po_terminie": late}


def test_tasks_filter_by_person_and_actionable_and_sort_by_due_date() -> None:
    steps = [a_step(1, 2, None), a_step(2, 2, date(2027, 5, 1)), a_step(3, 3, date(2027, 4, 1)),
             a_step(4, 2, date(2027, 3, 1), dzialanie=False)]
    assert [s["id"] for s in routes_pages.tasks(2, steps=steps)] == [2, 1]
    assert [s["id"] for s in routes_pages.tasks(2, all_open=True, steps=steps)] == [4, 2, 1]
    assert [s["id"] for s in routes_pages.tasks(None, steps=steps)] == [3, 2, 1]


def test_overdue_steps_most_days_first() -> None:
    steps = [a_step(1, 2, date(2027, 5, 1), late=16), a_step(2, 3, None), a_step(3, 2, date(2027, 1, 1), late=136),
             a_step(4, 3, date(2027, 4, 1), dzialanie=False, late=46)]
    assert [s["id"] for s in routes_pages.overdue_steps(steps)] == [3, 4, 1]


def test_inbox_button_returns_only_to_known_pages(fake_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes_pages, "check_inbox", lambda login: "Brak nowych wiadomości.")
    r = fake_client.post("/start/sprawdz-skrzynke", data={"wroc": "https://example.com/"}, follow_redirects=False)
    assert r.headers["location"] == "/"
    r = fake_client.post("/start/sprawdz-skrzynke", data={"wroc": "/opcje"}, follow_redirects=False)
    assert r.headers["location"] == "/opcje"


def test_check_inbox_says_when_mail_is_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    def not_configured() -> list[mail.IncomingEmail]:
        raise mail.MailNotConfigured("Brak GMAIL_ADDRESS lub GMAIL_APP_PASSWORD.")

    monkeypatch.setattr(mail, "fetch_unread", not_configured)
    assert routes_pages.check_inbox("bolek") == "Brak GMAIL_ADDRESS lub GMAIL_APP_PASSWORD."


def test_send_mail_refuses_a_recipient_outside_the_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(mail, "allowed", lambda address: False)
    monkeypatch.setattr(mail, "send", lambda *a, **k: sent.append(a))
    message = routes_pages.send_mail("bolek", "ktos@example.com", "Temat", "Treść", {})
    assert "nie jest dozwolony" in message and sent == []


def test_send_mail_needs_subject_and_body(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(mail, "send", lambda *a, **k: sent.append(a))
    assert routes_pages.send_mail("bolek", "a@b.pl", " ", "Treść", {}) == "Uzupełnij temat i treść."
    assert routes_pages.send_mail("bolek", None, "T", "Treść", {}) == "Brak adresu e-mail."
    assert sent == []


def test_unknown_ai_mode_is_refused(fake_client: TestClient) -> None:
    r = fake_client.post("/opcje/tryb-ai", data={"tryb_ai": "zawsze"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/opcje"


def test_unknown_mail_mode_is_refused(fake_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes_pages, "save_settings", lambda *a: pytest.fail("nothing may be saved"))
    r = fake_client.post("/opcje/tryb-poczty", data={"tryb_poczty": "poczta-golebia"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/opcje"


def test_history_names_the_simulated_mailbox() -> None:
    describe = projects._describe
    assert describe({"typ": "email_wyslany", "dane": {"adresaci": 5, "kanal": "demo"}}, {}) == \
        "E-mail wysłany (5 adresatów, skrzynka demo, bez sieci)"
    assert describe({"typ": "email_wyslany", "dane": {"adresaci": 3, "kanal": "smtp"}}, {}) == \
        "E-mail wysłany (3 adresatów)"
    assert describe({"typ": "skrzynka_sprawdzona", "dane": {"nowe": 3, "kanal": "demo"}}, {}) == \
        "Skrzynka sprawdzona (skrzynka demo, bez sieci)"
    assert describe({"typ": "skrzynka_sprawdzona", "dane": {}}, {}) == "Skrzynka sprawdzona"


# --- database tests ----------------------------------------------------------------------------


@pytest.fixture
def client(db_ready: None) -> TestClient:
    c = TestClient(app)
    assert c.post("/login", data={"login": "Bolek", "haslo": "123"}, follow_redirects=False).status_code == 303
    return c


@pytest.fixture
def rollback(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """db.tx that runs the routes' real SQL and then rolls back; `seen` holds what was written."""
    seen: dict[str, Any] = {"zdarzenia": []}

    @contextmanager
    def tx(actor: str, reason: str) -> Iterator[psycopg.Connection[Any]]:
        with db.connection() as conn, conn.transaction():
            conn.execute("SELECT set_config('app.actor', %s, true), set_config('app.reason', %s, true)",
                         (actor, reason))
            last = conn.execute("SELECT coalesce(max(id), 0) AS m FROM app.zdarzenie").fetchone()["m"]
            yield conn
            seen["ustawienia"] = {r["klucz"]: r["wartosc"] for r in conn.execute(
                "SELECT klucz, wartosc FROM app.ustawienia").fetchall()}
            seen["zdarzenia"] += conn.execute(
                "SELECT typ, aktor, projekt_id, dane FROM app.zdarzenie WHERE id > %s AND aktor = %s ORDER BY id",
                (last, actor)).fetchall()
            raise psycopg.Rollback()

    monkeypatch.setattr(db, "tx", tx)
    return seen


def events_of(seen: dict[str, Any], typ: str) -> list[dict[str, Any]]:
    return [e for e in seen["zdarzenia"] if e["typ"] == typ]


def bolek_id() -> int:
    return db.row("SELECT id FROM app.uzytkownik WHERE login = 'bolek'")["id"]


def an_owner() -> dict[str, Any]:
    return db.row("SELECT lokal_id, wlasciciel_id, nazwisko, telefon, email, rachunek_bankowy FROM crm.v_lokal "
                  "WHERE email IS NOT NULL AND rachunek_bankowy IS NOT NULL ORDER BY lokal_id LIMIT 1")


def section(text: str, sid: str) -> str:
    start = text.index(f'id="{sid}"')
    return text[start:text.index("</section>", start)]


def kpi_tiles(text: str) -> dict[str, str]:
    tiles = re.findall(r'<div class="kpi"><strong>([^<]+)</strong><span>([^<]+)</span>', text)
    return {label: value for value, label in tiles}


@pytest.fixture
def project(db_ready: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """A fresh project owned by bolek; soft-deleted afterwards so the demo never sees it."""
    monkeypatch.setattr(mail, "send", lambda *a, **k: pytest.fail("no email in these tests"))
    pid = projects.create_project("bolek", wspolnota_id=1, budynek_id=1, piony=[3, 4, 5], owner_id=bolek_id(),
                                  start_plan=date(2027, 7, 1), szablon="remont_z_inspektorem")
    steps = db.rows("SELECT id, nazwa FROM app.krok_projektu WHERE projekt_id = %s AND usunieto IS NULL "
                    "ORDER BY etap_nr, kolejnosc, id", (pid,))
    yield {"id": pid, "nazwa": db.row("SELECT nazwa FROM app.projekt WHERE id = %s", (pid,))["nazwa"], "kroki": steps}
    with db.tx("bolek", "Test: sprzątanie") as conn:
        conn.execute("UPDATE app.projekt SET usunieto = %s, usunal = 'test' WHERE id = %s",
                     (events.demo_now(conn), pid))
        events.log_event(conn, pid, "projekt_usuniety", "bolek", dane={"test": True})


# Beat 1 of the demo
@pytest.mark.db
def test_start_shows_tiles_filters_and_boxes(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "<title>Start · Star Holdings</title>" in r.text
    for text in ("Moje zadania", "Do zatwierdzenia", "Ostatnie zmiany", "Najbardziej zaległe", "Sprawdź skrzynkę",
                 'name="osoba"', ">Wszyscy</option>", 'name="pokaz"', "Wymagające działania", "Wszystkie otwarte"):
        assert text in r.text
    assert '<a href="/" class="active" aria-current="page">Start</a>' in r.text
    tiles = kpi_tiles(r.text)
    assert list(tiles) == ["Projekty w toku", "Zablokowane", "Kroki po terminie", "Do zatwierdzenia"]
    assert all(v.isdigit() for v in tiles.values())
    assert "<th>Kto</th>" not in section(r.text, "zadania")  # only when Osoba is Wszyscy


@pytest.mark.db
def test_start_filter_by_person(client: TestClient) -> None:
    lolek = db.row("SELECT id FROM app.uzytkownik WHERE login = 'lolek'")["id"]
    r = client.get("/", params={"osoba": "wszyscy", "pokaz": "otwarte"})
    assert "<h2>Zadania " in r.text and "<th>Kto</th>" in section(r.text, "zadania")
    assert '<option value="otwarte" selected>' in r.text and '<option value="wszyscy" selected>' in r.text
    r = client.get("/", params={"osoba": str(lolek)})
    assert "<h2>Zadania " in r.text and f'<option value="{lolek}" selected>' in r.text
    assert "<h2>Moje zadania " in client.get("/", params={"osoba": "999999"}).text  # unknown: back to me


@pytest.mark.db
def test_tasks_are_open_and_sorted_by_due_date(db_ready: None) -> None:
    uid = bolek_id()
    steps = routes_pages.open_steps()
    mine = routes_pages.tasks(uid, steps=steps)
    for t in mine:
        s = db.row("SELECT wlasciciel_id, status FROM app.krok_projektu WHERE id = %s", (t["id"],))
        assert s["wlasciciel_id"] == uid and s["status"] in ("nie_rozpoczety", "w_toku") and t["dzialanie"]
    due = [t["termin"] for t in mine]
    dated = [d for d in due if d is not None]
    assert dated == sorted(dated) and due == dated + [None] * (len(due) - len(dated))
    everyone = {t["id"] for t in routes_pages.tasks(None, all_open=True, steps=steps)}
    assert {t["id"] for t in mine} <= everyone and len(everyone) == len(steps)


@pytest.mark.db
def test_overdue_steps_show_in_the_box_tile_and_my_tasks(client: TestClient, project: dict[str, Any]) -> None:
    with db.connection() as conn:
        today = events.demo_today(conn)
    first, later = project["kroki"][0], project["kroki"][3]  # 1.1 actionable; 1.4 waits for 1.2 and 1.3
    projects.set_step_due("bolek", first["id"], today - timedelta(days=400))
    projects.set_step_due("bolek", later["id"], today - timedelta(days=399))
    late = routes_pages.overdue_steps()
    assert [s["id"] for s in late[:2]] == [first["id"], later["id"]]
    assert late[0]["po_terminie_txt"] == "400 dni po terminie"
    bolek = db.row("SELECT imie_nazwisko FROM app.uzytkownik WHERE login = 'bolek'")["imie_nazwisko"]
    assert late[0]["wlasciciel"] == bolek

    r = client.get("/")
    box = section(r.text, "najbardziej-zalegle")
    assert "400 dni po terminie" in box and "399 dni po terminie" in box and html.escape(first["nazwa"]) in box
    assert html.escape(web.short_project(project["nazwa"])) in box  # Start shortens "Remont balkonów – "
    assert int(kpi_tiles(r.text)["Kroki po terminie"]) >= 2
    tasks = section(r.text, "zadania")
    assert f'?krok={first["id"]}"' in tasks and '<span class="chip zablokowany">Po terminie</span>' in tasks
    assert f'?krok={later["id"]}"' not in tasks  # not actionable yet; Wszystkie otwarte shows it
    assert f'?krok={later["id"]}"' in client.get("/", params={"pokaz": "otwarte"}).text


@pytest.mark.db
def test_dane_overview_tiles(client: TestClient) -> None:
    r = client.get("/dane")
    assert r.status_code == 200
    n = db.row("SELECT count(*) AS n FROM crm.lokal")["n"]
    assert f'<div class="kpi glowny"><strong>{n}</strong><span>Lokale w zarządzie</span></div>' in r.text
    m2 = db.row("SELECT sum(powierzchnia_m2) AS s FROM crm.lokal")["s"]
    tiles = kpi_tiles(r.text)
    assert list(tiles) == ["Wspólnoty", "Budynki", "Powierzchnia lokali", "Powierzchnia balkonów",
                           "Właściciele bez e-maila"]
    assert tiles["Powierzchnia lokali"] == money.format_amount(m2, 0) + " m²"
    assert tiles["Wspólnoty"] == str(db.row("SELECT count(*) AS n FROM crm.wspolnota")["n"])
    assert tiles["Właściciele bez e-maila"] == str(
        db.row("SELECT count(*) AS n FROM crm.wlasciciel WHERE email IS NULL")["n"])


@pytest.mark.db
def test_dane_has_one_tile_per_wspolnota(client: TestClient) -> None:
    r = client.get("/dane")
    w = db.row("SELECT id, nazwa FROM crm.wspolnota ORDER BY id LIMIT 1")
    lok = db.row("SELECT count(*) AS n, sum(l.powierzchnia_m2) AS m2 FROM crm.lokal l "
                 "JOIN crm.klatka k ON k.id = l.klatka_id JOIN crm.budynek b ON b.id = k.budynek_id "
                 "WHERE b.wspolnota_id = %s", (w["id"],))
    nb = db.row("SELECT count(*) AS n FROM crm.budynek WHERE wspolnota_id = %s", (w["id"],))["n"]
    section = r.text.split('id="wspolnoty"')[1].split('<form method="get"')[0]
    assert section.count('<div class="wspolnota">') == db.row("SELECT count(*) AS n FROM crm.wspolnota")["n"]
    tile = section.split(f"<strong>{html.escape(w['nazwa'])}</strong>")[1].split("</dl>")[0]
    assert f"<dd>{money.format_amount(lok['m2'], 0)} m²</dd>" in tile
    assert f"<dt>Budynki</dt><dd>{nb}</dd>" in tile and f"<dt>Lokale</dt><dd>{lok['n']}</dd>" in tile


def test_dane_tiles_are_left_out_when_the_database_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(*_a: Any, **_k: Any) -> Any:
        raise db.DatabaseUnavailable("down")
    monkeypatch.setattr(db, "rows", down)
    assert routes_pages.communities() == []


def test_step_edit_is_described_in_polish() -> None:
    e = {"typ": "krok_zmieniony", "dane": {"zmiany": {"nazwa": {"z": "A", "na": "B"},
                                                       "opis": {"z": None, "na": "Cel"}}}}
    assert projects.describe(e, {}, {}) == "Krok zmieniony: nazwa „A” → „B”, cel kroku"
    e = {"typ": "krok_zmieniony", "dane": {"zmiany": {"wskazowki": {"z": [], "na": ["x"]}}}}
    assert projects.describe(e, {}, {}) == "Krok zmieniony: jak to zrobić"


# Check 12
@pytest.mark.db
def test_dane_finds_an_owner_with_address_phone_and_email(client: TestClient) -> None:
    o = an_owner()
    adres = db.row("SELECT adres_lokalu, wspolnota FROM crm.v_lokal WHERE lokal_id = %s", (o["lokal_id"],))
    r = client.get("/dane", params={"q": o["nazwisko"]})
    assert r.status_code == 200
    for value in (o["telefon"], o["email"], adres["adres_lokalu"], adres["wspolnota"]):
        assert html.escape(value) in r.text
    assert f"/dane/wlasciciel/{o['lokal_id']}?q=" in r.text


@pytest.mark.db
def test_dane_live_search_returns_only_the_results(client: TestClient) -> None:
    o = an_owner()
    r = client.get("/dane/wyniki", params={"q": o["nazwisko"]}, headers={"HX-Request": "true"})
    assert r.status_code == 200 and "<html" not in r.text and "<h1>" not in r.text
    assert f'<a href="/dane/wlasciciel/{o["lokal_id"]}?q=' in r.text and html.escape(o["telefon"]) in r.text
    for header in ("Imię i nazwisko", "Adres lokalu", "Telefon", "E-mail", "Wspólnota"):
        assert f"<th>{header}</th>" in r.text
    k = db.row("SELECT id, nazwa, nip, telefon FROM crm.kontrahent ORDER BY id LIMIT 1")
    r = client.get("/dane/wyniki", params={"q": k["nip"]})
    assert f'<a href="/dane/firma/{k["id"]}?q=' in r.text and html.escape(k["nazwa"]) in r.text
    assert "<th>NIP</th>" in r.text and html.escape(k["telefon"]) in r.text


@pytest.mark.db
def test_dane_finds_a_company_by_nip(client: TestClient) -> None:
    k = db.row("SELECT id, nazwa, nip FROM crm.kontrahent ORDER BY id LIMIT 1")
    r = client.get("/dane", params={"q": k["nip"]})
    assert html.escape(k["nazwa"]) in r.text and f"/dane/firma/{k['id']}?q=" in r.text


@pytest.mark.db
def test_opening_a_card_logs_dane_podglad(client: TestClient) -> None:
    o = an_owner()
    last = db.row("SELECT coalesce(max(id), 0) AS m FROM app.zdarzenie")["m"]
    r = client.get(f"/dane/wlasciciel/{o['lokal_id']}")
    assert r.status_code == 200
    for text in ("Zadzwoń", "Napisz e-mail", "Kopiuj", 'href="tel:+48', html.escape(o["rachunek_bankowy"])):
        assert text in r.text
    found = db.rows("SELECT projekt_id, dane FROM app.zdarzenie WHERE id > %s AND typ = 'dane_podglad' "
                    "AND aktor = 'bolek'", (last,))
    assert len(found) == 1 and found[0]["projekt_id"] is None
    assert found[0]["dane"]["wlasciciel_id"] == o["wlasciciel_id"] and found[0]["dane"]["lokal_id"] == o["lokal_id"]

    k = db.row("SELECT id FROM crm.kontrahent ORDER BY id LIMIT 1")
    assert client.get(f"/dane/firma/{k['id']}").status_code == 200
    found = db.rows("SELECT dane FROM app.zdarzenie WHERE id > %s AND typ = 'dane_podglad' AND aktor = 'bolek' "
                    "ORDER BY id", (last,))
    assert found[-1]["dane"]["kontrahent_id"] == k["id"]
    assert client.get("/dane/wlasciciel/999999").status_code == 404


@pytest.mark.db
def test_card_email_goes_through_mail_send(client: TestClient, rollback: dict[str, Any],
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[Any, ...]] = []
    monkeypatch.setattr(mail, "allowed", lambda address: True)
    monkeypatch.setattr(mail, "send", lambda to, subject, body, **k: sent.append((to, subject, body))
                        or mail.Sent("<t@x>", mail.CHANNEL_SMTP))
    o = an_owner()
    r = client.post(f"/dane/wlasciciel/{o['lokal_id']}/email",
                    data={"temat": "Termin remontu", "tresc": "Dzień dobry.", "q": o["nazwisko"]})
    [(to, subject, body)] = sent
    assert (subject, body) == ("Termin remontu", "Dzień dobry.")
    assert to.startswith('"') and to.endswith(f' (właściciel lokalu)" <{o["email"]}>') and o["nazwisko"] in to
    assert html.escape(f" {o['nazwisko']} (właściciel lokalu).") in r.text
    ev = events_of(rollback, "email_wyslany")
    assert ev and ev[0]["projekt_id"] is None and ev[0]["dane"]["lokal_id"] == o["lokal_id"]


@pytest.mark.db
def test_opcje_shows_every_section(client: TestClient) -> None:
    r = client.get("/opcje")
    assert r.status_code == 200
    assert "<title>Opcje · Star Holdings</title>" in r.text
    for text in ("Data demo", "Dni bez ruchu do blokady", "Na żywo", "Najpierw pamięć", "Tylko pamięć", "Poczta",
                 "Wyślij testowy e-mail", "Sprawdź skrzynkę", "Presety", "Użytkownicy", "bolek", "lolek",
                 "<th>Imię i nazwisko</th>", "<h2>MCP</h2>", "Resetuj demo", "Tak, resetuj", "Anuluj"):
        assert text in r.text
    for u in projects.users():
        assert f"<tr><td>{html.escape(u['imie_nazwisko'])}</td><td>{u['login']}</td></tr>" in r.text
    assert "confirm(" not in r.text  # the confirmation is inside the page


@pytest.mark.db
def test_opcje_mcp_section(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes_pages, "mcp_status", lambda: None)
    assert "Serwer MCP niedostępny" in client.get("/opcje").text
    monkeypatch.setattr(routes_pages, "mcp_status",
                        lambda: {"wlaczony": True, "adres": "/mcp", "narzedzia": ["szukaj_danych", "lista_projektow"]})
    r = client.get("/opcje")
    assert "Włączony" in r.text and "/mcp" in r.text and "szukaj_danych, lista_projektow" in r.text
    assert "Serwer MCP niedostępny" not in r.text


@pytest.mark.db
def test_opcje_saves_the_demo_clock_and_ai_mode(client: TestClient, rollback: dict[str, Any]) -> None:
    current = db.row("SELECT wartosc FROM app.ustawienia WHERE klucz = 'zegar_demo'")["wartosc"]
    new_day = (date.fromisoformat(current) + timedelta(days=3)).isoformat()
    r = client.post("/opcje/zegar", data={"zegar_demo": new_day, "inactivity_days": "7"})
    assert "Zapisano ustawienia." in r.text
    assert rollback["ustawienia"]["zegar_demo"] == new_day and rollback["ustawienia"]["inactivity_days"] == "7"
    ev = events_of(rollback, "ustawienia_zmienione")
    assert ev and ev[-1]["projekt_id"] is None and ev[-1]["dane"]["zmiany"]["zegar_demo"]["na"] == new_day

    mode = "live" if rollback["ustawienia"].get("tryb_ai") == "cache_only" else "cache_only"
    r = client.post("/opcje/tryb-ai", data={"tryb_ai": mode})
    assert rollback["ustawienia"]["tryb_ai"] == mode
    assert ("Tryb AI: Tylko pamięć." if mode == "cache_only" else "Tryb AI: Na żywo.") in r.text
    # the rollback kept the shared database as it was
    assert db.row("SELECT wartosc FROM app.ustawienia WHERE klucz = 'zegar_demo'")["wartosc"] == current


@pytest.mark.db
def test_opcje_switches_the_mail_mode(client: TestClient, rollback: dict[str, Any]) -> None:
    current = mail.mode()                     # each request is rolled back: switch to the other mode
    other = mail.MODE_GMAIL if current == mail.MODE_DEMO else mail.MODE_DEMO
    r = client.post("/opcje/tryb-poczty", data={"tryb_poczty": other})
    assert rollback["ustawienia"]["tryb_poczty"] == other
    assert f"Poczta: {mail.MODES[other]}." in r.text
    assert 'name="tryb_poczty"' in r.text and f'<option value="{current}" selected>' in r.text
    assert any(e["dane"]["zmiany"].get("tryb_poczty") for e in events_of(rollback, "ustawienia_zmienione"))


@pytest.mark.db
def test_demo_menu_offers_in_the_simulated_mailbox_need_no_gmail(client: TestClient, rollback: dict[str, Any],
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    import demo.inject_offers as injector

    monkeypatch.setattr(mail, "mode", lambda: mail.MODE_DEMO)
    monkeypatch.setattr(injector, "main", lambda: pytest.fail("the Gmail injector must not run"))
    before = int(db.row("SELECT coalesce((SELECT wartosc FROM app.ustawienia WHERE klucz = %s), '1') AS r",
                        (mail.DEMO_ROUND_SETTING,))["r"])
    r = client.post("/demo/oferty", data={"wroc": "/"})
    assert "Skrzynka demo: 3 oferty czekają." in r.text
    assert rollback["ustawienia"][mail.DEMO_ROUND_SETTING] == str(before + 1)


@pytest.mark.db
def test_sprawdz_skrzynke_stores_new_mail(client: TestClient, rollback: dict[str, Any],
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    fake = mail.IncomingEmail(message_id=f"<test-{uuid4()}@pages>", sender="Firma Test <oferty@example.com>",
                              to="demo@example.com", subject="Oferta testowa", date=None, body="Treść")
    monkeypatch.setattr(mail, "fetch_unread", lambda: [fake])
    r = client.post("/start/sprawdz-skrzynke", data={"wroc": "/"})
    assert "Nowe wiadomości: 1." in r.text
    ev = events_of(rollback, "skrzynka_sprawdzona")
    assert ev and ev[0]["projekt_id"] is None and ev[0]["dane"]["nowe"] == 1


@pytest.mark.db
def test_opcje_test_email_goes_to_the_demo_inbox(client: TestClient, rollback: dict[str, Any],
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(mail, "allowed", lambda address: True)
    monkeypatch.setattr(mail, "send", lambda to, subject, body, **k: sent.append(to)
                        or mail.Sent("<t@x>", mail.CHANNEL_SMTP))
    r = client.post("/opcje/test-email")
    assert sent == [routes_pages.config.demo_inbox()] and "Wiadomość wysłana do" in r.text


# Check 19 (the real reset is never run here: it would wipe the other tests' data)
@pytest.mark.db
def test_reset_demo_flashes_the_counts_and_keeps_the_session(client: TestClient, rollback: dict[str, Any],
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    from db import seed as demo_seed

    calls: list[int] = []
    monkeypatch.setattr(demo_seed, "reset_demo", lambda log=None: calls.append(1) or {"lokale": 406, "uzytkownicy": 3})
    r = client.post("/opcje/reset")
    assert calls == [1]
    assert "Demo zresetowane: lokale 406, użytkownicy 3." in r.text
    assert client.get("/", follow_redirects=False).status_code == 200  # still logged in
    assert events_of(rollback, "demo_zresetowane")


def test_only_phone_like_queries_match_on_digits() -> None:
    assert routes_pages._search_params("501 100-201")["d"] == "501100201"
    assert routes_pages._search_params("Lipowa 14 m. 3")["d"] == ""
    assert routes_pages._search_params("12")["d"] == ""
