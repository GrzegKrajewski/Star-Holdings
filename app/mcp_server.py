"""MCP server (Model Context Protocol): lets an AI assistant read the projects and add a comment.

Mounted at /mcp in app/main.py (streamable HTTP, stateless, JSON responses). Every request needs
`Authorization: Bearer <MCP_TOKEN>`; without MCP_TOKEN the endpoint answers 503. The tools never return
the owners' or residents' personal data (names, emails, phones, bank accounts); the only write is
dodaj_komentarz, which goes through projects.add_comment (audited, with an event) as actor "mcp".
"""

from __future__ import annotations

import hmac
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app import config, db, events, projects, rules

PATH = "/mcp"
AKTOR = "mcp"
MAX_KOMENTARZ = 2000

server = MCPServer(
    "Star Holdings – Remonty",
    instructions="Projekty remontowe wspólnot: lista projektów, etapy i kroki, zaległe kroki, komentarz do kroku. "
                 "Numer kroku (np. 1.2) to etap i pozycja kroku w etapie, jak w aplikacji.",
    log_level="WARNING",   # MCPServer calls logging.basicConfig; WARNING keeps the root logger as quiet as before
)
READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def token() -> str:
    return config.env("MCP_TOKEN")


def _plain(value: Any) -> Any:
    """JSON-safe values: Decimal → str, dates → ISO."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


@contextmanager
def _errors() -> Iterator[None]:
    """Expected failures reach the assistant as a Polish message instead of a generic error."""
    try:
        yield
    except db.DatabaseUnavailable as e:
        raise ToolError("Baza danych jest niedostępna.") from e
    except projects.ActionError as e:
        raise ToolError(str(e)) from e


def _view(kod: str) -> dict[str, Any]:
    found = db.row("SELECT id FROM app.projekt WHERE upper(kod) = upper(%s) AND usunieto IS NULL", (kod.strip(),))
    view = projects.project_view(found["id"]) if found else None
    if view is None:
        raise ToolError(f"Nie ma projektu {kod}. Kody projektów zwraca lista_projektow.")
    return view


# --- tools -------------------------------------------------------------------------------------

@server.tool(annotations=READ)
def lista_projektow() -> dict[str, Any]:
    """Wszystkie aktywne projekty remontowe: kod, nazwa, kolumna na tablicy Kanban, uwaga (powód blokady
    albo brak ruchu), właściciel i postęp (kroki zakończone/wszystkie)."""
    with _errors():
        board = projects.board()
        today = projects.clock()[0]
    projekty = [{"kod": c["kod"], "nazwa": c["nazwa"], "kolumna": c["kolumna"], "uwaga": c["uwaga"],
                 "wlasciciel": c["wlasciciel"], "postep": f"{c['zrobione']}/{c['razem']}"}
                for cards in board.values() for c in cards]
    return _plain({"dzis": today, "projekty": sorted(projekty, key=lambda p: p["kod"])})


@server.tool(annotations=READ)
def projekt(kod: Annotated[str, Field(description="Kod projektu, np. PRJ-001-2026-01")]) -> dict[str, Any]:
    """Jeden projekt: etapy ze statusem i postępem oraz kroki z numerem (np. 1.2), nazwą, blokami, torem,
    statusem, właścicielem, terminem i informacją, czy są po terminie. Bez danych osobowych mieszkańców."""
    with _errors():
        v = _view(kod)
        user_names = {u["id"]: u["imie_nazwisko"] for u in projects.users()}
    p = v["projekt"]
    etapy = [{
        "nr": st["nr"], "nazwa": st["nazwa"], "status": rules.STATUS_LABEL.get(st["status"], st["status"]),
        "postep": f"{st['zrobione']}/{st['razem']}", "po_terminie": st["po_terminie"],
        "kroki": [{"numer": s["numer"], "nazwa": s["nazwa"], "bloki": sorted(s["bloki"] or {}), "tor": s["tor"],
                   "status": rules.STATUS_LABEL.get(s["status"], s["status"]), "opcjonalny": s["opcjonalny"],
                   "wlasciciel": user_names.get(s["wlasciciel_id"]), "termin": s["termin"],
                   "po_terminie": s["po_terminie"]} for s in st["kroki"]],
    } for st in v["etapy"]]
    return _plain({"kod": p["kod"], "nazwa": p["nazwa"], "wspolnota": p["wspolnota"], "budynek": p["budynek"],
                   "kolumna": v["kolumna"].name, "uwaga": v["kolumna"].note, "wlasciciel": p["wlasciciel"],
                   "postep": f"{v['zrobione']}/{v['razem']}", "dzis": v["dzis"], "etapy": etapy})


# Step numbers as project_view shows them: position within the stage, ordered by kolejnosc, id.
OVERDUE_SQL = """
    SELECT * FROM (
        SELECT k.nazwa, k.status, k.termin, k.etap_nr, p.kod, p.nazwa AS projekt_nazwa,
               u.imie_nazwisko AS wlasciciel,
               row_number() OVER (PARTITION BY k.projekt_id, k.etap_nr ORDER BY k.kolejnosc, k.id) AS poz
        FROM app.krok_projektu k
        JOIN app.projekt p ON p.id = k.projekt_id AND p.usunieto IS NULL
        LEFT JOIN app.uzytkownik u ON u.id = k.wlasciciel_id
        WHERE k.usunieto IS NULL
    ) s
    WHERE termin < %s AND status <> ALL(%s)
    ORDER BY termin, kod, etap_nr, poz
    LIMIT %s
"""


@server.tool(annotations=READ)
def zalegle_kroki(limit: Annotated[int, Field(description="Ile kroków zwrócić (1–50)")] = 5) -> dict[str, Any]:
    """Otwarte kroki po terminie (według zegara demo), najbardziej zaległe najpierw: projekt, numer
    i nazwa kroku, status, właściciel, termin i liczba dni po terminie."""
    limit = max(1, min(int(limit), 50))
    with _errors(), db.connection() as conn:
        today = events.demo_today(conn)
        found = conn.execute(OVERDUE_SQL, (today, list(rules.DONE), limit)).fetchall()
    kroki = [{"projekt": r["kod"], "projekt_nazwa": r["projekt_nazwa"], "numer": f"{r['etap_nr']}.{r['poz']}",
              "nazwa": r["nazwa"], "status": rules.STATUS_LABEL.get(r["status"], r["status"]),
              "wlasciciel": r["wlasciciel"], "termin": r["termin"], "dni_po_terminie": (today - r["termin"]).days}
             for r in found]
    return _plain({"dzis": today, "kroki": kroki})


@server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False,
                                         open_world_hint=False))
def dodaj_komentarz(
    kod: Annotated[str, Field(description="Kod projektu, np. PRJ-001-2026-01")],
    krok_nr: Annotated[str, Field(description="Numer kroku jak w aplikacji, np. 1.2")],
    tresc: Annotated[str, Field(description="Treść komentarza")],
) -> dict[str, Any]:
    """Dodaje komentarz do kroku projektu (autor: mcp). Jedyna operacja zapisu; zostaje w historii projektu."""
    tresc = tresc.strip()
    if len(tresc) > MAX_KOMENTARZ:
        raise ToolError(f"Komentarz jest za długi (najwyżej {MAX_KOMENTARZ} znaków).")
    with _errors():
        v = _view(kod)
        step = next((s for st in v["etapy"] for s in st["kroki"] if s["numer"] == krok_nr.strip()), None)
        if step is None:
            raise ToolError(f"Projekt {v['projekt']['kod']} nie ma kroku {krok_nr}.")
        projects.add_comment(AKTOR, step["id"], tresc)
    return {"dodano": True, "projekt": v["projekt"]["kod"], "krok": step["numer"], "nazwa": step["nazwa"],
            "tresc": tresc}


NARZEDZIA = [f.__name__ for f in (lista_projektow, projekt, zalegle_kroki, dodaj_komentarz)]


def status() -> dict[str, Any]:
    """For the Opcje page. Never touches the database."""
    return {"wlaczony": bool(token()), "adres": PATH, "narzedzia": list(NARZEDZIA)}


# --- HTTP endpoint and lifespan ----------------------------------------------------------------

_manager: StreamableHTTPSessionManager | None = None


@asynccontextmanager
async def running() -> AsyncIterator[None]:
    """Run the session manager for the app's lifetime. The SDK allows one run() per manager, so each
    lifespan builds a fresh one (tests start the app more than once)."""
    global _manager
    server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        # The bearer token protects the endpoint; the SDK's Host check would refuse the Render hostname.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    manager = server.session_manager
    async with manager.run():
        _manager = manager
        try:
            yield
        finally:
            _manager = None


class Endpoint:
    """ASGI app at /mcp: 503 without MCP_TOKEN, 401 without the right bearer token, else the MCP server.
    A class instance, so Starlette's Route passes it every method as raw ASGI."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        expected = token()
        if not expected:
            await JSONResponse({"detail": "MCP wyłączony"}, status_code=503)(scope, receive, send)
            return
        scheme, _, given = Headers(scope=scope).get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), expected.encode()):
            await JSONResponse({"detail": "Brak tokenu albo nieprawidłowy token"}, status_code=401,
                               headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        if _manager is None:
            await JSONResponse({"detail": "MCP nie jest uruchomiony"}, status_code=503)(scope, receive, send)
            return
        await _manager.handle_request(scope, receive, send)


endpoint = Endpoint()
