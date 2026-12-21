"""The MCP server at /mcp: bearer-token guard, tool list over HTTP, and the four tools against the database.

The database tests (RUN_DB_TESTS=1) use the database as it is: they create their own project and
soft-delete it afterwards, never resetting the demo data.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from app import db, events, mcp_server, projects
from app.main import app

TOKEN = "test-token-1234567890"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


def rpc(client: TestClient, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    r = client.post("/mcp", headers=HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    assert r.status_code == 200, r.text
    return r.json()


def test_status_for_opcje(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_TOKEN", raising=False)
    assert mcp_server.status() == {"wlaczony": False, "adres": "/mcp",
                                   "narzedzia": ["lista_projektow", "projekt", "zalegle_kroki", "dodaj_komentarz"]}
    monkeypatch.setenv("MCP_TOKEN", TOKEN)
    assert mcp_server.status()["wlaczony"] is True


def test_without_mcp_token_the_endpoint_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_TOKEN", raising=False)
    r = TestClient(app).post("/mcp", headers=HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 503 and r.json()["detail"] == "MCP wyłączony"


@pytest.mark.parametrize("authorization", [None, "Bearer wrong-token", f"Basic {TOKEN}", TOKEN])
def test_missing_or_wrong_token_is_401(monkeypatch: pytest.MonkeyPatch, authorization: str | None) -> None:
    monkeypatch.setenv("MCP_TOKEN", TOKEN)
    headers = {"Accept": HEADERS["Accept"]} | ({"Authorization": authorization} if authorization else {})
    r = TestClient(app).post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


def test_tools_list_through_the_mounted_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TOKEN", TOKEN)
    with TestClient(app) as client:   # runs the lifespan, which starts the session manager
        tools = rpc(client, "tools/list")["result"]["tools"]
    assert [t["name"] for t in tools] == mcp_server.NARZEDZIA
    by_name = {t["name"]: t for t in tools}
    assert by_name["dodaj_komentarz"]["inputSchema"]["required"] == ["kod", "krok_nr", "tresc"]
    assert by_name["lista_projektow"]["annotations"]["readOnlyHint"] is True


def test_the_app_can_start_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SDK's session manager runs once; each lifespan builds a new one."""
    monkeypatch.setenv("MCP_TOKEN", TOKEN)
    for _ in range(2):
        with TestClient(app) as client:
            assert rpc(client, "tools/list")["result"]["tools"]


# --- the tools, against the database -------------------------------------------------------------

def bolek() -> dict[str, Any]:
    return db.row("SELECT id, imie_nazwisko FROM app.uzytkownik WHERE login = 'bolek'")


@pytest.fixture
def project(db_ready: None) -> Iterator[dict[str, Any]]:
    """A fresh project owned by bolek; soft-deleted afterwards so the demo never sees it."""
    pid = projects.create_project("bolek", wspolnota_id=1, budynek_id=1, piony=[3, 4, 5], owner_id=bolek()["id"],
                                  start_plan=None, szablon="remont_balkonow_z_inspektorem")
    steps = db.rows("SELECT id, etap_nr, nazwa FROM app.krok_projektu WHERE projekt_id = %s AND usunieto IS NULL "
                    "ORDER BY etap_nr, kolejnosc, id", (pid,))
    yield {"id": pid, "kod": db.row("SELECT kod FROM app.projekt WHERE id = %s", (pid,))["kod"], "kroki": steps}
    with db.tx("bolek", "Test: sprzątanie") as conn:
        conn.execute("UPDATE app.projekt SET usunieto = %s, usunal = 'test' WHERE id = %s", (events.demo_now(conn), pid))
        events.log_event(conn, pid, "projekt_usuniety", "bolek", dane={"test": True})


@pytest.mark.db
def test_lista_projektow(project: dict[str, Any]) -> None:
    out = mcp_server.lista_projektow()
    json.dumps(out)   # JSON-serialisable as returned
    mine = next(p for p in out["projekty"] if p["kod"] == project["kod"])
    assert mine["kolumna"] == "Nie rozpoczęte" and mine["uwaga"] is None
    assert mine["wlasciciel"] == bolek()["imie_nazwisko"]
    assert mine["postep"] == f"0/{len(project['kroki'])}"
    assert set(mine) == {"kod", "nazwa", "kolumna", "uwaga", "wlasciciel", "postep"}


@pytest.mark.db
def test_projekt_shows_stages_and_numbered_steps_without_personal_data(project: dict[str, Any]) -> None:
    out = mcp_server.projekt(project["kod"].lower())
    text = json.dumps(out, ensure_ascii=False)
    assert out["kod"] == project["kod"] and out["postep"] == f"0/{len(project['kroki'])}"
    assert [e["nr"] for e in out["etapy"]] == [1, 2, 3, 4, 5, 6]
    first_stage = [s for s in project["kroki"] if s["etap_nr"] == 1]
    assert [k["nazwa"] for k in out["etapy"][0]["kroki"]] == [s["nazwa"] for s in first_stage]
    step = out["etapy"][0]["kroki"][1]
    assert step["numer"] == "1.2" and step["status"] == "Nie rozpoczęty" and step["po_terminie"] is False
    assert step["wlasciciel"] == bolek()["imie_nazwisko"]
    assert set(step) == {"numer", "nazwa", "typ", "tor", "status", "opcjonalny", "wlasciciel", "termin", "po_terminie"}
    assert "@" not in text and "telefon" not in text and "konto" not in text
    with pytest.raises(ToolError, match="Nie ma projektu"):
        mcp_server.projekt("PRJ-NIE-ISTNIEJE")


@pytest.mark.db
def test_zalegle_kroki_most_overdue_first(project: dict[str, Any]) -> None:
    today = projects.clock()[0]
    first, second = project["kroki"][0], project["kroki"][1]
    projects.set_step_due("bolek", second["id"], today - timedelta(days=399))
    projects.set_step_due("bolek", first["id"], today - timedelta(days=400))
    out = mcp_server.zalegle_kroki(limit=50)
    json.dumps(out)
    assert out["dzis"] == today.isoformat()
    days = [k["dni_po_terminie"] for k in out["kroki"]]
    assert days == sorted(days, reverse=True) and min(days) > 0
    mine = [k for k in out["kroki"] if k["projekt"] == project["kod"]]
    assert [(k["numer"], k["dni_po_terminie"]) for k in mine] == [("1.1", 400), ("1.2", 399)]
    assert mine[0]["termin"] == (today - timedelta(days=400)).isoformat()
    assert len(mcp_server.zalegle_kroki(limit=1)["kroki"]) == 1


@pytest.mark.db
def test_dodaj_komentarz_writes_one_note_as_mcp(project: dict[str, Any]) -> None:
    step = project["kroki"][1]   # 1.2
    out = mcp_server.dodaj_komentarz(project["kod"], "1.2", "  Zarząd prosi o termin oględzin.  ")
    assert out == {"dodano": True, "projekt": project["kod"], "krok": "1.2", "nazwa": step["nazwa"],
                   "tresc": "Zarząd prosi o termin oględzin."}
    notes = db.rows("SELECT autor, tresc FROM app.notatka WHERE krok = %s", (str(step["id"]),))
    assert notes == [{"autor": "mcp", "tresc": "Zarząd prosi o termin oględzin."}]
    ev = db.rows("SELECT aktor FROM app.zdarzenie WHERE krok = %s AND typ = 'notatka_dodana'", (str(step["id"]),))
    assert ev == [{"aktor": "mcp"}]
    with pytest.raises(ToolError, match="nie ma kroku 9.9"):
        mcp_server.dodaj_komentarz(project["kod"], "9.9", "x")
    with pytest.raises(ToolError, match="pusty"):
        mcp_server.dodaj_komentarz(project["kod"], "1.2", "   ")


@pytest.mark.db
def test_tool_call_through_the_endpoint(project: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TOKEN", TOKEN)
    with TestClient(app) as client:
        result = rpc(client, "tools/call", {"name": "projekt", "arguments": {"kod": project["kod"]}})["result"]
    assert result.get("isError") in (None, False)
    assert result["structuredContent"]["kod"] == project["kod"]
    assert json.loads(result["content"][0]["text"])["kod"] == project["kod"]
