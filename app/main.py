"""Remonty: the app, login and the tabs (APP_SPEC 5). Project routes live in app/routes_projects.py."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app import auth, config, db, panels, routes_projects
from app.web import TABS, CurrentUser, LoginRequired, page

log = logging.getLogger("remonty")
APP_DIR = config.ROOT / "app"
__all__ = ["TABS", "app"]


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
app.include_router(routes_projects.router)
for _router in panels.load():
    app.include_router(_router)


@app.exception_handler(LoginRequired)
async def to_login(request: Request, _exc: LoginRequired) -> Response:
    if request.headers.get("HX-Request"):
        return Response(status_code=204, headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)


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


@app.get("/dane", response_class=HTMLResponse)
def dane(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "tab.html", user, "dane", tytul="Dane")


@app.get("/instrukcja", response_class=HTMLResponse)
def instrukcja(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "tab.html", user, "instrukcja", tytul="Instrukcja")


@app.get("/opcje", response_class=HTMLResponse)
def opcje(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "tab.html", user, "opcje", tytul="Opcje")
