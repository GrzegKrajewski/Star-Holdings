"""Step-type panels (APP_SPEC 5.3, 6.7).

Each module in this package registers a context builder for one or more step types with
@register(...) and may expose a FastAPI `router` for its POST actions. The project view renders
templates/panels/<typ>.html (or the template the builder names) with `panel` = the context.
A builder that fails shows an error box instead of breaking the page.
"""

from __future__ import annotations

import logging
import pkgutil
from collections.abc import Callable
from importlib import import_module
from typing import Any

from fastapi import APIRouter

log = logging.getLogger("remonty")
Builder = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], dict[str, Any]]  # (projekt, krok, user)
_BUILDERS: dict[str, Builder] = {}
_ROUTERS: list[APIRouter] = []


def register(*types: str) -> Callable[[Builder], Builder]:
    def deco(fn: Builder) -> Builder:
        for t in types:
            _BUILDERS[t] = fn
        return fn
    return deco


def context_for(projekt: dict[str, Any], krok: dict[str, Any] | None, user: dict[str, Any]) -> dict[str, Any] | None:
    if not krok or krok["typ"] not in _BUILDERS:
        return None
    try:
        ctx = _BUILDERS[krok["typ"]](projekt, krok, user)
    except Exception as e:  # keep the project page usable during a demo
        log.exception("Panel %s failed", krok["typ"])
        return {"template": "panels/_blad.html", "blad": str(e)}
    ctx.setdefault("template", f"panels/{krok['typ']}.html")
    return ctx


def load() -> list[APIRouter]:
    """Import every panel module once and return their routers."""
    for m in pkgutil.iter_modules(__path__):
        mod = import_module(f"{__name__}.{m.name}")
        router = getattr(mod, "router", None)
        if isinstance(router, APIRouter) and router not in _ROUTERS:
            _ROUTERS.append(router)
    return _ROUTERS
