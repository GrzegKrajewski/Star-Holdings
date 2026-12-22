"""Database tests (RUN_DB_TESTS=1). They reset the demo data in DATABASE_URL."""

from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import auth, db

pytestmark = pytest.mark.db


def test_reset_leaves_the_demo_safe_modes(seeded: dict[str, int]) -> None:
    """Resetuj demo: stored AI answers only and the simulated mailbox, so the presenter cannot forget."""
    settings = {r["klucz"]: r["wartosc"] for r in db.rows("SELECT klucz, wartosc FROM app.ustawienia")}
    assert settings["tryb_ai"] == "cache_only" and settings["tryb_poczty"] == "demo"


def test_reset_creates_users_and_administrators(seeded: dict[str, int]) -> None:
    assert seeded["uzytkownicy"] == 3
    assert seeded["administratorzy"] == 3


@pytest.mark.parametrize("login", ["admin", "Bolek", "lolek"])
def test_each_user_logs_in_with_123(seeded: dict[str, int], login: str) -> None:
    assert auth.authenticate(login, "123") is not None


def test_wrong_password_and_unknown_user_are_refused(seeded: dict[str, int]) -> None:
    assert auth.authenticate("bolek", "1234") is None
    assert auth.authenticate("nikt", "123") is None


def test_bolek_and_lolek_link_to_crm_administrators(seeded: dict[str, int]) -> None:
    rows = db.rows(
        "SELECT u.login, a.imie FROM app.uzytkownik u "
        "JOIN crm.administrator a ON a.id = u.administrator_id ORDER BY u.login"
    )
    assert [(r["login"], r["imie"]) for r in rows] == [("bolek", "Bolek"), ("lolek", "Lolek")]


def test_seed_writes_are_audited_with_actor(seeded: dict[str, int]) -> None:
    r = db.row("SELECT count(*) AS n FROM audit.zmiana WHERE tabela = 'uzytkownik' AND aktor = 'seed'")
    assert r is not None and r["n"] == 3


def test_rows_cannot_be_deleted(seeded: dict[str, int]) -> None:
    with pytest.raises(psycopg.errors.RaiseException, match="usuwanie jest wyłączone"):
        with db.tx("test", "próba usunięcia") as conn:
            conn.execute("DELETE FROM app.uzytkownik WHERE login = 'admin'")


def test_audit_log_is_append_only(seeded: dict[str, int]) -> None:
    with pytest.raises(psycopg.errors.RaiseException, match="tylko dopisywanie"):
        with db.tx("test", "próba zmiany") as conn:
            conn.execute("UPDATE audit.zmiana SET aktor = 'ktoś'")


def test_data_api_roles_have_no_access(seeded: dict[str, int]) -> None:
    r = db.row("SELECT has_schema_privilege('anon', 'app', 'USAGE') AS anon_app")
    assert r is not None and r["anon_app"] is False


def test_login_through_the_app(seeded: dict[str, int]) -> None:
    from app.main import app

    client = TestClient(app)
    r = client.post("/login", data={"login": "Bolek", "haslo": "123"}, follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/").text
    assert "Bolek" in page and "Wyloguj" in page
    assert client.post("/login", data={"login": "Bolek", "haslo": "zle"}).status_code == 401
