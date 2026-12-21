"""Remonty: routes (APP_SPEC 5). Phase 1: login, the top bar and five empty tabs."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app import auth, config, db

log = logging.getLogger("remonty")
APP_DIR = config.ROOT / "app"
templates = Jinja2Templates(directory=APP_DIR / "templates")

TABS = (
    ("start", "Start", "/"),
    ("projekty", "Projekty", "/projekty"),
    ("dane", "Dane", "/dane"),
    ("instrukcja", "Instrukcja", "/instrukcja"),
    ("opcje", "Opcje", "/opcje"),
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    if config.database_url():
        try:
            db.pool()
        except Exception:  # the app still serves /health and the login page
            log.exception("The database pool could not be opened")
    yield
    db.close()


app = FastAPI(title="Remonty", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.session_secret(),
    session_cookie="remonty_sesja",
    max_age=12 * 3600,
    same_site="lax",
    https_only=config.on_render(),
)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


class LoginRequired(Exception):
    """Raised by require_user when nobody is logged in."""


def require_user(request: Request) -> auth.User:
    user = auth.current_user(request)
    if user is None:
        raise LoginRequired
    return user


CurrentUser = Annotated[auth.User, Depends(require_user)]


@app.exception_handler(LoginRequired)
async def to_login(request: Request, _exc: LoginRequired) -> Response:
    if request.headers.get("HX-Request"):
        return Response(status_code=204, headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)


def page(request: Request, template: str, user: auth.User | None, active: str = "", **ctx: Any) -> HTMLResponse:
    return templates.TemplateResponse(request, template, {"user": user, "tabs": TABS, "active": active, **ctx})


@app.get("/health")
def health() -> JSONResponse:
    return JSONResponse({"status": "ok", "database": db.ping()})


@app.get("/login", response_class=HTMLResponse, response_model=None)
def login_form(request: Request) -> Response:
    if auth.current_user(request):
        return RedirectResponse("/", status_code=303)
    return page(request, "login.html", None)


@app.post("/login", response_class=HTMLResponse, response_model=None)
def login(
    request: Request,
    login: Annotated[str, Form()] = "",
    haslo: Annotated[str, Form()] = "",
) -> Response:
    try:
        user = auth.authenticate(login, haslo)
    except db.DatabaseUnavailable:
        log.exception("Login failed: database unavailable")
        response = page(request, "login.html", None, blad="Baza danych jest niedostępna.", login=login)
        response.status_code = 503
        return response
    if user is None:
        response = page(request, "login.html", None, blad="Nieprawidłowy login lub hasło.", login=login)
        response.status_code = 401
        return response
    auth.log_in(request, user)
    return RedirectResponse("/", status_code=303)


@app.get("/wyloguj")
def logout(request: Request) -> RedirectResponse:
    auth.log_out(request)
    return RedirectResponse("/login", status_code=303)


@app.get("/", response_class=HTMLResponse)
def start(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "tab.html", user, "start", tytul="Start")


@app.get("/projekty", response_class=HTMLResponse)
def projekty(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "tab.html", user, "projekty", tytul="Projekty")


@app.get("/dane", response_class=HTMLResponse)
def dane(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "tab.html", user, "dane", tytul="Dane")


@app.get("/instrukcja", response_class=HTMLResponse)
def instrukcja(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "tab.html", user, "instrukcja", tytul="Instrukcja")


@app.get("/opcje", response_class=HTMLResponse)
def opcje(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "tab.html", user, "opcje", tytul="Opcje")
