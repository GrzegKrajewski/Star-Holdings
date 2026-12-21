"""Step blocks (docs/BLOCKS.md, APP_SPEC 5.3, 6.7).

Every step is one card; its template switches on up to four blocks under `bloki`: pola, email,
lista_lokali, rozliczenie. Each block is one module here that registers a context builder with
@register(name) and exposes a FastAPI `router` for its POST actions, plus one partial
templates/bloki/<name>.html that gets `blok` (the context) and `cfg` (the step's config).
A builder that fails shows an error box instead of breaking the page.
"""

from __future__ import annotations

import logging
import smtplib
from collections.abc import Callable
from importlib import import_module
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from app import db, mail, money, presets, projects
from app.web import flash, redirect

log = logging.getLogger("remonty")
Builder = Callable[[dict[str, Any], dict[str, Any], Any, dict[str, Any]], dict[str, Any]]  # (projekt, krok, cfg, user)
_BUILDERS: dict[str, Builder] = {}
MODULES = ("pola", "email", "lista_lokali", "rozliczenie")


def register(name: str) -> Callable[[Builder], Builder]:
    def deco(fn: Builder) -> Builder:
        _BUILDERS[name] = fn
        return fn
    return deco


def context_for(projekt: dict[str, Any], krok: dict[str, Any] | None, user: dict[str, Any]) -> list[dict[str, Any]]:
    """The step's blocks in their fixed order, each {"nazwa", "template", "cfg", "blok"}."""
    out: list[dict[str, Any]] = []
    bloki = (krok or {}).get("bloki") or {}
    for name in presets.BLOCKS:
        if name not in bloki or name not in _BUILDERS:
            continue
        try:
            ctx = _BUILDERS[name](projekt, krok or {}, bloki[name], user)
            out.append({"nazwa": name, "template": f"bloki/{name}.html", "cfg": bloki[name], "blok": ctx})
        except Exception as e:  # keep the project page usable during a demo
            log.exception("Block %s failed", name)
            out.append({"nazwa": name, "template": "bloki/_blad.html", "cfg": bloki[name], "blok": {"blad": str(e)}})
    return out


def load() -> list[APIRouter]:
    """Import every block module once and return their routers."""
    return [import_module(f"{__name__}.{m}").router for m in MODULES]


# --- shared by the block routes -----------------------------------------------------------

def step(kid: int, blok: str | None = None) -> dict[str, Any]:
    """The step row (404 if missing, or if it does not have the block)."""
    s = db.row(f"SELECT {projects.STEP_COLS} FROM app.krok_projektu WHERE id = %s AND usunieto IS NULL", (kid,))
    if s is None or (blok and blok not in (s["bloki"] or {})):
        raise HTTPException(404, "Nie ma takiego kroku.")
    return s


def project(pid: int) -> dict[str, Any]:
    p = db.row(projects.PROJECT_SQL + " AND p.id = %s", (pid,))
    if p is None:
        raise HTTPException(404, "Nie ma takiego projektu.")
    return p


def back(s: dict[str, Any]) -> Response:
    return redirect(f"/projekty/{s['projekt_id']}?krok={s['id']}")


ERRORS = (projects.ActionError, money.MoneyError, money.FourEyesError, mail.RecipientRefused, mail.MailNotConfigured)


def run(request: Request, s: dict[str, Any], action: Callable[[], str | None]) -> Response:
    """Run a block action, flash its message (or the Polish error) and go back to the step."""
    try:
        message = action()
        if message:
            flash(request, message)
    except ERRORS as e:
        flash(request, str(e))
    except (smtplib.SMTPException, OSError) as e:
        flash(request, f"Nie udało się wysłać wiadomości: {e}")
    return back(s)
