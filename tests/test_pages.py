"""Start, Dane, Opcje and Instrukcja (APP_SPEC 5.1, 5.4-5.6; checks 2, 12, 19, 20).

Tests without the `db` mark need no database. Database tests use `db_ready` (no reset). Writes that
would change shared state (settings, the inbox, the reset) run through a db.tx that rolls back, and
no test ever sends a real email or resets the database.
"""

from __future__ import annotations

import html
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import auth, db, mail, routes_pages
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
                 "## Scenariusz demo", "8. Powrót do Projektów"):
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


def test_dane_asks_for_two_characters(fake_client: TestClient) -> None:
    r = fake_client.get("/dane", params={"q": "a"})
    assert "Wpisz co najmniej 2 znaki." in r.text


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


# Beat 1 of the demo
@pytest.mark.db
def test_start_shows_the_three_boxes(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    for text in ("Moje zadania", "Do zatwierdzenia", "Ostatnie zmiany", "Sprawdź skrzynkę"):
        assert text in r.text
    assert '<a href="/" class="active" aria-current="page">Start</a>' in r.text


@pytest.mark.db
def test_my_tasks_are_mine_open_and_sorted_by_due_date(db_ready: None) -> None:
    uid = bolek_id()
    tasks = routes_pages.my_tasks(uid)
    for t in tasks:
        s = db.row("SELECT wlasciciel_id, status FROM app.krok_projektu WHERE id = %s", (t["id"],))
        assert s["wlasciciel_id"] == uid and s["status"] in ("nie_rozpoczety", "w_toku")
    due = [t["termin"] for t in tasks]
    dated = [d for d in due if d is not None]
    assert dated == sorted(dated) and due == dated + [None] * (len(due) - len(dated))


# Check 12
@pytest.mark.db
def test_dane_finds_an_owner_with_phone_email_and_account(client: TestClient) -> None:
    o = an_owner()
    r = client.get("/dane", params={"q": o["nazwisko"]})
    assert r.status_code == 200
    for value in (o["telefon"], o["email"], o["rachunek_bankowy"]):
        assert html.escape(value) in r.text
    assert f"/dane/wlasciciel/{o['lokal_id']}?q=" in r.text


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
    monkeypatch.setattr(mail, "send", lambda to, subject, body, **k: sent.append((to, subject, body)) or "<t@x>")
    o = an_owner()
    r = client.post(f"/dane/wlasciciel/{o['lokal_id']}/email",
                    data={"temat": "Termin remontu", "tresc": "Dzień dobry.", "q": o["nazwisko"]})
    assert sent == [(o["email"], "Termin remontu", "Dzień dobry.")]
    assert html.escape(f"Wiadomość wysłana do {o['email']}.") in r.text
    ev = events_of(rollback, "email_wyslany")
    assert ev and ev[0]["projekt_id"] is None and ev[0]["dane"]["lokal_id"] == o["lokal_id"]


@pytest.mark.db
def test_opcje_shows_every_section(client: TestClient) -> None:
    r = client.get("/opcje")
    assert r.status_code == 200
    for text in ("Data demo", "Dni bez ruchu do blokady", "Na żywo", "Najpierw pamięć", "Tylko pamięć", "Poczta",
                 "Wyślij testowy e-mail", "Sprawdź skrzynkę", "Presety", "Użytkownicy", "bolek", "lolek",
                 "Resetuj demo", "Tak, resetuj", "Anuluj"):
        assert text in r.text
    assert "confirm(" not in r.text  # the confirmation is inside the page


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
    monkeypatch.setattr(mail, "send", lambda to, subject, body, **k: sent.append(to) or "<t@x>")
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
