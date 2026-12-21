"""Shared web helpers: templates and filters, the tabs, the login guard, flash messages."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app import auth, config, rules

templates = Jinja2Templates(directory=config.ROOT / "app" / "templates")

TABS = (
    ("start", "Start", "/"),
    ("projekty", "Projekty", "/projekty"),
    ("dane", "Dane", "/dane"),
    ("instrukcja", "Instrukcja", "/instrukcja"),
    ("opcje", "Opcje", "/opcje"),
)


def fmt_date(v: date | datetime | None) -> str:
    return v.strftime("%d.%m.%Y") if v else ""


def fmt_datetime(v: datetime | None) -> str:
    return v.strftime("%d.%m.%Y %H:%M") if v else ""


def initials(name: str | None) -> str:
    parts = (name or "?").split()
    return "".join(p[0] for p in parts[:2]).upper()


def kb(size: int) -> str:
    return f"{size / 1024:.0f} KB" if size < 1024 * 1024 else f"{size / 1024 / 1024:.1f} MB"


def short_project(name: str | None) -> str:
    """'Remont balkonów – WM Lipowa 14, piony 3–5' -> 'WM Lipowa 14, piony 3–5' for compact tables."""
    return (name or "").replace("Remont balkonów – ", "")


def number(value: Any) -> str:
    """'49.24' or Decimal('85000.00') -> '49,24' / '85 000,00' (Polish, two places); '' when empty."""
    from app import money
    try:
        return money.format_amount(money.to_decimal(str(value))) if value not in (None, "") else ""
    except (money.MoneyError, ValueError):
        return str(value)


templates.env.filters.update(data=fmt_date, czas=fmt_datetime, inicjaly=initials, kb=kb, krotko=short_project,
                             liczba=number)
templates.env.globals.update(STATUS_LABEL=rules.STATUS_LABEL, COLUMN_STATUS=rules.COLUMN_STATUS)


class LoginRequired(Exception):
    """Raised by require_user when nobody is logged in."""


def require_user(request: Request) -> auth.User:
    user = auth.current_user(request)
    if user is None:
        raise LoginRequired
    return user


CurrentUser = Annotated[auth.User, Depends(require_user)]


def flash(request: Request, text: str) -> None:
    request.session["komunikat"] = text


def page(request: Request, template: str, user: auth.User | None, active: str = "",
         status_code: int = 200, **ctx: Any) -> HTMLResponse:
    message = request.session.pop("komunikat", None)
    return templates.TemplateResponse(
        request, template,
        {"user": user, "tabs": TABS, "active": active, "komunikat": message, **ctx},
        status_code=status_code,
    )


def partial(request: Request, template: str, **ctx: Any) -> HTMLResponse:
    """An HTMX fragment: no layout, and it leaves any pending flash message alone."""
    return templates.TemplateResponse(request, template, ctx)


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)
