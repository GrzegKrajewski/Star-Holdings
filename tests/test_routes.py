"""Routes without a database (conftest clears DATABASE_URL)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import auth, config, db
from app.main import TABS, app

TAB_PATHS = [href for _key, _label, href in TABS]


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_health_answers_without_a_database(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "database_url", lambda: "")
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "not configured"}


def test_login_page_is_in_polish(client: TestClient) -> None:
    r = client.get("/login")
    assert r.status_code == 200
    for text in ("Login", "Hasło", "Zaloguj", "Star Holdings", 'lang="pl"'):
        assert text in r.text
    assert "Dane syntetyczne" not in r.text   # removed from the UI at the user's request
    assert 'class="bar"' not in r.text  # no top bar before login


@pytest.mark.parametrize("path", TAB_PATHS)
def test_every_tab_needs_a_login(client: TestClient, path: str) -> None:
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_htmx_requests_are_sent_to_login_by_header(client: TestClient) -> None:
    r = client.get("/projekty", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.headers["HX-Redirect"] == "/login"


def test_login_says_when_the_database_is_down(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(login: str, haslo: str) -> None:
        raise db.DatabaseUnavailable("test")

    monkeypatch.setattr(auth, "authenticate", unavailable)
    r = client.post("/login", data={"login": "bolek", "haslo": "123"})
    assert r.status_code == 503
    assert "Baza danych jest niedostępna." in r.text


def test_static_files_are_served(client: TestClient) -> None:
    assert client.get("/static/style.css").status_code == 200
    js = client.get("/static/htmx.min.js")
    assert js.status_code == 200 and 'version:"2.' in js.text


def test_top_bar_after_login(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "authenticate", lambda login, haslo: auth.User(id=2, login="bolek", name="Bolek"))
    r = client.post("/login", data={"login": "bolek", "haslo": "123"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"

    page = client.get("/dane").text
    for label in ("Start", "Projekty", "Dane", "Instrukcja", "Opcje", "Bolek", "Wyloguj", "Star Holdings", "Demo"):
        assert label in page
    assert '<a href="/dane" class="active" aria-current="page">Dane</a>' in page
    assert page.count('aria-current="page"') == 1

    client.get("/wyloguj")
    assert client.get("/", follow_redirects=False).status_code == 303


def test_wrong_password_is_refused(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "authenticate", lambda login, haslo: None)
    r = client.post("/login", data={"login": "bolek", "haslo": "zle"})
    assert r.status_code == 401
    assert "Nieprawidłowy login lub hasło." in r.text
