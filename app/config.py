"""Settings from environment variables. A local .env fills in what the environment lacks."""

from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("remonty")


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines into os.environ, never overriding a variable that is already set."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


load_dotenv()


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def database_url() -> str:
    return env("DATABASE_URL")


def on_render() -> bool:
    """Render sets RENDER=true in every service."""
    return env("RENDER").lower() == "true"


_ephemeral_secret = secrets.token_urlsafe(48)


def session_secret() -> str:
    value = env("SESSION_SECRET")
    if not value:
        log.warning("SESSION_SECRET is not set: sessions end when the app restarts.")
        return _ephemeral_secret
    return value


def demo_inbox() -> str:
    """The demo Gmail account; every demo party's email is one of its plus-addresses."""
    return env("GMAIL_ADDRESS") or "remonty.demo@gmail.com"


def plus_address(tag: str) -> str:
    local, _, domain = demo_inbox().partition("@")
    return f"{local}+{tag}@{domain}"


def ai_mode() -> str:
    mode = env("AI_MODE", "cache_first")
    return mode if mode in ("live", "cache_first", "cache_only") else "cache_first"
