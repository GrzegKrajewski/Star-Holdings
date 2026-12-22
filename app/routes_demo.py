"""Demo quick actions (the "Demo" menu, top right): run the demo's helpers without leaving the app.

Included by app/main.py.
"""

from __future__ import annotations

import contextlib
import imaplib
import io
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from app import auth, config, db, events, mail
from app.web import CurrentUser, flash, redirect

router = APIRouter()


def _back(wroc: str) -> str:
    return wroc if wroc.startswith("/") and not wroc.startswith("//") else "/"


@router.post("/demo/oferty")
def inject_offers(request: Request, user: CurrentUser, wroc: Annotated[str, Form()] = "/") -> Response:
    if mail.mode() == mail.MODE_DEMO:   # the simulated mailbox: no Gmail, the offers wait in the app
        with db.tx(user["login"], "Wstrzyknij 3 oferty") as conn:
            runda = mail.demo_new_round(conn)
            events.log_event(conn, None, "ustawienia_zmienione", user["login"],  # type: ignore[arg-type]
                             dane={"zmiany": {mail.DEMO_ROUND_SETTING: {"na": str(runda)}}})
        flash(request, "Skrzynka demo: 3 oferty czekają. Kliknij „Sprawdź skrzynkę”.")
        return redirect(_back(wroc))
    from demo import inject_offers as injector
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = injector.main()
    lines = (out.getvalue() if code == 0 else err.getvalue()).strip().splitlines()
    flash(request, lines[-1] if lines else ("Gotowe." if code == 0 else "Nie udało się dodać ofert."))
    return redirect(_back(wroc))


@router.post("/demo/skrzynka")
def check_inbox(request: Request, user: CurrentUser, wroc: Annotated[str, Form()] = "/") -> Response:
    from app.routes_pages import check_inbox as fetch
    flash(request, fetch(user["login"]))
    return redirect(_back(wroc))


@router.post("/demo/email")
def test_email(request: Request, user: CurrentUser, wroc: Annotated[str, Form()] = "/") -> Response:
    try:
        sent = mail.send([config.demo_inbox()], "Star Holdings – test poczty",
                         "Wiadomość testowa wysłana z menu Demo aplikacji Star Holdings.")
        via = {mail.CHANNEL_IMAP: " przez IMAP (SMTP zablokowany na serwerze)",
               mail.CHANNEL_DEMO: " (skrzynka demo: zapisano w aplikacji, bez sieci)"}.get(sent.channel, "")
        flash(request, f"Wysłano testowy e-mail do {config.demo_inbox()}{via}.")
    except (mail.RecipientRefused, mail.MailNotConfigured) as e:
        flash(request, str(e))
    except (OSError, imaplib.IMAP4.error) as e:
        flash(request, f"Nie udało się wysłać: {e}")
    return redirect(_back(wroc))


@router.post("/demo/api")
def test_api(request: Request, user: CurrentUser, wroc: Annotated[str, Form()] = "/") -> Response:
    """Lists the available models (free, no tokens) and checks the configured ones are there."""
    import anthropic
    from app.ai import client as ai
    key = config.env("ANTHROPIC_API_KEY")
    if not key:
        flash(request, f"Brak klucza API. Tryb AI: {ai.current_mode()} – działa tylko pamięć.")
        return redirect(_back(wroc))
    try:
        ids = {m.id for m in anthropic.Anthropic(api_key=key, max_retries=0, timeout=15).models.list(limit=100)}
        models = [m for m in (ai.default_model(), ai.fallback_model()) if m]
        missing = [m for m in models if m not in ids]
        flash(request, f"API AI działa. Modele: {', '.join(models)}." if not missing
              else f"API działa, ale brak modelu: {', '.join(missing)}.")
    except anthropic.APIError as e:
        flash(request, f"API AI niedostępne: {e.__class__.__name__}.")
    return redirect(_back(wroc))


@router.get("/demo/projekt")
def demo_project(request: Request, user: CurrentUser) -> Response:
    row = db.row("SELECT p.id AS pid, k.id AS kid FROM app.projekt p JOIN app.krok_projektu k ON k.projekt_id = p.id "
                 "WHERE p.budynek_id = 1 AND p.usunieto IS NULL AND k.nr = '1.2' AND k.usunieto IS NULL "
                 "ORDER BY p.id LIMIT 1")
    if row is None:
        flash(request, "Nie ma projektu demo. Zresetuj demo.")
        return redirect("/projekty")
    return redirect(f"/projekty/{row['pid']}?krok={row['kid']}")


@router.post("/demo/reset")
def reset(request: Request, user: CurrentUser) -> Response:
    from db.seed import reset_demo
    counts = reset_demo()
    fresh = db.row("SELECT id, login, imie_nazwisko FROM app.uzytkownik WHERE login = %s", (user["login"],))
    if fresh:
        auth.log_in(request, auth.User(id=fresh["id"], login=fresh["login"], name=fresh["imie_nazwisko"]))
    flash(request, f"Demo zresetowane: {counts.get('projekty', 0)} projektów, {counts.get('lokale', 0)} lokali.")
    return redirect("/projekty")
