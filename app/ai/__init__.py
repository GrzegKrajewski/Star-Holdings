"""AI drafts (APP_SPEC 8). Every Claude call goes through app.ai.client.run()."""

from app.ai.actions import ACTIONS, PLACEHOLDERS, fill_placeholders
from app.ai.client import (
    UNAVAILABLE,
    AIResult,
    current_mode,
    default_model,
    export_cache,
    fallback_model,
    record_outcome,
    run,
)

__all__ = [
    "ACTIONS",
    "PLACEHOLDERS",
    "UNAVAILABLE",
    "AIResult",
    "current_mode",
    "default_model",
    "export_cache",
    "fallback_model",
    "fill_placeholders",
    "record_outcome",
    "run",
]
