"""The one AI wrapper (APP_SPEC 8.2). Every Claude call in the app goes through run().

run(action, inputs) returns an AIResult and never raises for AI failures: a timeout, an API error,
a refusal, output that fails validation or a missing key all give ok=False with the message
"AI niedostępne – użyj szablonu" and an editable template.

- Models: AI_DEFAULT_MODEL (then the legacy CLAUDE_MODEL, then claude-haiku-5-5) answers first.
  If it fails in a live call, AI_FALLBACK_MODEL (when set and different) gets one retry within
  the same 60 s budget.
- Structured output: each action's pydantic model becomes a JSON schema in output_config.format;
  the reply is validated with the same model before anything is returned.
- Cache: key = action + sha256 of the canonical inputs and the documents' sha256 (no model name).
  Modes live | cache_first | cache_only; Opcje (app.ustawienia.tryb_ai) overrides AI_MODE.
- Log: each call writes an ai_wywolanie event when it belongs to a project; record_outcome() writes
  the person's verdict (ai_wynik), which gives the edit rate.

The transport, cache store and event log are injectable, so tests need no network or database.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import logging
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import anthropic
import psycopg
import pydantic
from psycopg.types.json import Jsonb

from app import config, db, events
from app.ai import actions

log = logging.getLogger("remonty.ai")

UNAVAILABLE = "AI niedostępne – użyj szablonu"
MODES = ("live", "cache_first", "cache_only")
DEFAULT_MODEL = "claude-haiku-5-5"
PROMPTS_DIR = config.ROOT / "prompts"
CACHE_FILE = config.ROOT / "demo" / "ai_cache.json"

TOTAL_TIMEOUT_S = 60.0  # APP_SPEC 8.2: the whole call, retry included
PRIMARY_SHARE = 0.6  # with a fallback model configured, the first model gets 60% of the budget
MIN_RETRY_S = 8.0  # don't start a retry with less time than this

# Models that accept server-side refusal fallbacks (fallbacks="default"); Haiku 5.5 does not.
SERVER_FALLBACK_MODELS = frozenset(
    {"claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2"}
)
SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"

Document = tuple[str, bytes]  # (filename, PDF bytes)


# --- Configuration -----------------------------------------------------------------------------


def default_model() -> str:
    return config.env("AI_DEFAULT_MODEL") or config.env("CLAUDE_MODEL") or DEFAULT_MODEL


def fallback_model() -> str | None:
    """The retry model, or None when unset or equal to the default."""
    value = config.env("AI_FALLBACK_MODEL")
    return value if value and value != default_model() else None


def current_mode() -> str:
    """Opcje's tryb_ai from app.ustawienia, else AI_MODE. A missing database falls back to AI_MODE."""
    value = ""
    try:
        with db.connection() as conn:
            value = events.setting(conn, "tryb_ai", "")
    except (db.DatabaseUnavailable, psycopg.Error) as e:
        log.info("tryb_ai not read from the database (%s); using AI_MODE", e)
    return value if value in MODES else config.ai_mode()


# --- Result ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AIResult:
    """What a route shows in the "Szkic AI" box.

    ok=True: `data` is the validated output (a dict in the action's shape).
    ok=False: `message` is UNAVAILABLE, `template` the plain-text template and `data` the
    template in the action's shape, so the same form can render it for editing.
    """

    ok: bool
    action: str
    data: dict[str, Any]
    key: str
    model: str | None = None  # the model that answered (None: template)
    from_cache: bool = False
    fallback_used: bool = False  # answered by AI_FALLBACK_MODEL after the default failed
    ms: int = 0
    message: str | None = None
    template: str | None = None
    error: str | None = None  # technical reason, for logs only


# --- Cache key ---------------------------------------------------------------------------------


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    raise TypeError(f"Not JSON serialisable for an AI input: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      default=_json_default)


def cache_key(action: str, inputs: dict[str, Any], documents: Sequence[Document] = ()) -> str:
    """action + sha256 over the canonical inputs and each document's sha256, in order."""
    payload = {
        "inputs": inputs,
        "documents": [hashlib.sha256(content).hexdigest() for _, content in documents],
    }
    return f"{action}:{hashlib.sha256(canonical_json(payload).encode('utf-8')).hexdigest()}"


# --- Cache stores ------------------------------------------------------------------------------


@dataclass(frozen=True)
class CacheEntry:
    result: dict[str, Any]
    model: str


class CacheStore(Protocol):
    def get(self, key: str) -> CacheEntry | None: ...

    def put(self, key: str, action: str, result: dict[str, Any], model: str, aktor: str) -> None: ...

    def all(self) -> list[dict[str, Any]]: ...


class DbCacheStore:
    """app.ai_cache. Database trouble degrades to a cache miss, never to an error."""

    def get(self, key: str) -> CacheEntry | None:
        try:
            found = db.row("SELECT wynik, model FROM app.ai_cache WHERE klucz = %s", (key,))
        except (db.DatabaseUnavailable, psycopg.Error) as e:
            log.warning("AI cache read failed: %s", e)
            return None
        return CacheEntry(found["wynik"], found["model"]) if found else None

    def put(self, key: str, action: str, result: dict[str, Any], model: str, aktor: str) -> None:
        try:
            with db.tx(aktor, f"Pamięć AI: {action}") as conn:
                conn.execute(
                    "INSERT INTO app.ai_cache (klucz, akcja, wynik, model, utworzono) "
                    "VALUES (%s, %s, %s, %s, now() AT TIME ZONE 'Europe/Warsaw') "
                    "ON CONFLICT (klucz) DO UPDATE SET wynik = EXCLUDED.wynik, "
                    "model = EXCLUDED.model, utworzono = EXCLUDED.utworzono",
                    (key, action, Jsonb(result), model),
                )
        except (db.DatabaseUnavailable, psycopg.Error) as e:
            log.warning("AI cache write failed: %s", e)

    def all(self) -> list[dict[str, Any]]:
        return db.rows("SELECT klucz, akcja, wynik, model, utworzono FROM app.ai_cache ORDER BY klucz")


@dataclass
class MemoryCacheStore:
    """For tests and runs without a database."""

    entries: dict[str, dict[str, Any]] = field(default_factory=dict)

    def get(self, key: str) -> CacheEntry | None:
        found = self.entries.get(key)
        return CacheEntry(found["wynik"], found["model"]) if found else None

    def put(self, key: str, action: str, result: dict[str, Any], model: str, aktor: str) -> None:
        self.entries[key] = {"klucz": key, "akcja": action, "wynik": result, "model": model,
                             "utworzono": datetime.now().replace(microsecond=0)}

    def all(self) -> list[dict[str, Any]]:
        return [self.entries[k] for k in sorted(self.entries)]


def export_cache(path: Path | str = CACHE_FILE, store: CacheStore | None = None) -> int:
    """Write the cache to demo/ai_cache.json in the shape db/seed.py restores. Returns the row count."""
    rows = (store or DbCacheStore()).all()
    out = [
        {"klucz": r["klucz"], "akcja": r["akcja"], "wynik": r["wynik"], "model": r["model"],
         "utworzono": r["utworzono"].isoformat() if hasattr(r["utworzono"], "isoformat")
         else str(r["utworzono"])}
        for r in sorted(rows, key=lambda r: r["klucz"])
    ]
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return len(out)


# --- Transport (the only code that touches the SDK) ----------------------------------------------


@dataclass(frozen=True)
class Request:
    model: str
    system: str
    content: list[dict[str, Any]]  # user message content blocks (documents, then the text)
    schema: dict[str, Any]
    effort: str
    max_tokens: int
    timeout: float


@dataclass(frozen=True)
class Reply:
    text: str  # the text blocks joined (the JSON answer)
    stop_reason: str | None
    model: str  # the model that produced the message (a server-side fallback can change it)


class Transport(Protocol):
    def __call__(self, request: Request) -> Reply: ...


class NoApiKey(RuntimeError):
    pass


class AnthropicTransport:
    """Claude Messages API: structured output via output_config.format, no sampling parameters.

    Adaptive thinking is the default on Haiku 5.5 and Sonnet 5.5, so `thinking` is not sent.
    Models in SERVER_FALLBACK_MODELS also get server-side refusal fallbacks (fallbacks="default").
    The SDK's own retries are off: the fallback model is the retry, inside one 60 s budget.
    """

    def __init__(self, client: Any = None) -> None:
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            key = config.env("ANTHROPIC_API_KEY")
            if not key:
                raise NoApiKey("ANTHROPIC_API_KEY is not set")
            self._client = anthropic.Anthropic(api_key=key, max_retries=0, timeout=TOTAL_TIMEOUT_S)
        return self._client

    def __call__(self, request: Request) -> Reply:
        params: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": [{"role": "user", "content": request.content}],
            "output_config": {
                "effort": request.effort,
                "format": {"type": "json_schema", "schema": request.schema},
            },
            "timeout": request.timeout,
        }
        if request.model in SERVER_FALLBACK_MODELS:
            params["betas"] = [SERVER_FALLBACK_BETA]
            params["fallbacks"] = "default"
        response = self._get_client().beta.messages.create(**params)
        text = "".join(block.text for block in response.content if block.type == "text")
        return Reply(text=text, stop_reason=response.stop_reason,
                     model=getattr(response, "model", None) or request.model)


_default_transport: AnthropicTransport | None = None


def _transport() -> Transport:
    global _default_transport
    if _default_transport is None:
        _default_transport = AnthropicTransport()
    return _default_transport


# --- Event log ---------------------------------------------------------------------------------

EventLog = Callable[[int, int | None, str, dict[str, Any]], None]


def _db_event_log(projekt_id: int, krok_id: int | None, aktor: str, dane: dict[str, Any]) -> None:
    try:
        with db.tx(aktor, f"AI: {dane['akcja']}") as conn:
            events.log_event(conn, projekt_id, "ai_wywolanie", aktor, krok=krok_id, dane=dane,
                             zrodlo=events.AI)
    except (db.DatabaseUnavailable, psycopg.Error) as e:
        log.warning("ai_wywolanie not logged: %s", e)


OUTCOMES = ("accepted", "edited", "rejected")


def record_outcome(conn: psycopg.Connection[Any], projekt_id: int, krok_id: int | None, action: str,
                   outcome: str, aktor: str) -> int:
    """Log what the person did with a draft (ai_wynik): accepted, edited or rejected.

    Call it inside the route's own db.tx(), next to the write it belongs to.
    """
    actions.get(action)
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {OUTCOMES}, not {outcome!r}")
    return events.log_event(conn, projekt_id, "ai_wynik", aktor, krok=krok_id,
                            dane={"akcja": action, "wynik": outcome}, zrodlo=events.CZLOWIEK)


# --- Prompt and request building ---------------------------------------------------------------


def load_prompt(action: str) -> str:
    return (PROMPTS_DIR / actions.get(action).prompt_file).read_text(encoding="utf-8")


def output_schema(action: str) -> dict[str, Any]:
    """The JSON schema sent as output_config.format (unsupported constraints moved to descriptions)."""
    return anthropic.transform_schema(actions.get(action).output)


def build_content(inputs: dict[str, Any], documents: Sequence[Document]) -> list[dict[str, Any]]:
    """PDFs first as base64 document blocks titled with their filename, then the inputs as JSON."""
    content: list[dict[str, Any]] = [
        {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf",
                       "data": base64.standard_b64encode(data).decode("ascii")},
            "title": filename,
        }
        for filename, data in documents
    ]
    text = "Dane wejściowe (JSON):\n" + json.dumps(inputs, ensure_ascii=False, indent=2,
                                                 sort_keys=True, default=_json_default)
    if documents:
        names = "\n".join(f"{i}. {name}" for i, (name, _) in enumerate(documents, start=1))
        text = f"Załączniki PDF, w kolejności:\n{names}\n\n{text}"
    content.append({"type": "text", "text": text})
    return content


def _validate(action: str, text: str) -> dict[str, Any]:
    """Parse and validate the reply with the action's model; raises on anything invalid."""
    model = actions.get(action).output
    return model.model_validate(json.loads(text)).model_dump(mode="json")


# --- run() -------------------------------------------------------------------------------------


def run(
    action: str,
    inputs: dict[str, Any],
    *,
    documents: Iterable[Document] = (),
    projekt_id: int | None = None,
    krok_id: int | None = None,
    aktor: str = "system",
    mode: str | None = None,
    transport: Transport | None = None,
    store: CacheStore | None = None,
    event_log: EventLog | None = None,
) -> AIResult:
    """Run one AI action. Never raises for AI failures; see the module docstring.

    `mode`, `transport`, `store` and `event_log` default to Opcje/AI_MODE, the Claude API,
    app.ai_cache and app.zdarzenie; tests pass their own.
    """
    spec = actions.get(action)
    docs = list(documents)
    mode = mode if mode in MODES else current_mode()
    store = store if store is not None else DbCacheStore()
    started = time.monotonic()
    key = cache_key(action, inputs, docs)

    result: AIResult | None = None
    if mode in ("cache_first", "cache_only"):
        result = _from_cache(spec, key, store)
    if result is None and mode == "cache_only":
        result = _fallback(spec, key, "cache_only: no cached answer")
    if result is None:
        result = _live(spec, key, inputs, docs, transport or _transport(), started)
        if result.ok and result.model:
            store.put(key, action, result.data, result.model, aktor)

    ms = int((time.monotonic() - started) * 1000)
    result = replace(result, ms=ms)
    if projekt_id is not None:
        dane = {"akcja": action, "model": result.model, "z_pamieci": result.from_cache, "ms": ms,
                "model_zapasowy": result.fallback_used, "ok": result.ok, "tryb": mode}
        (event_log or _db_event_log)(projekt_id, krok_id, aktor, dane)
    return result


def _from_cache(spec: actions.Action, key: str, store: CacheStore) -> AIResult | None:
    entry = store.get(key)
    if entry is None:
        return None
    try:
        data = spec.output.model_validate(entry.result).model_dump(mode="json")
    except pydantic.ValidationError:
        log.warning("Cached %s answer no longer matches its schema; ignored", spec.name)
        return None
    return AIResult(ok=True, action=spec.name, data=data, key=key, model=entry.model, from_cache=True)


def _fallback(spec: actions.Action, key: str, error: str) -> AIResult:
    return AIResult(ok=False, action=spec.name, data=copy.deepcopy(spec.fallback), key=key,
                    message=UNAVAILABLE, template=spec.template, error=error)


def _live(spec: actions.Action, key: str, inputs: dict[str, Any], docs: list[Document],
          transport: Transport, started: float) -> AIResult:
    try:
        system = load_prompt(spec.name)
        schema = output_schema(spec.name)
        content = build_content(inputs, docs)
    except Exception as e:  # a missing prompt file or unserialisable input: still show the template
        log.exception("AI %s: request could not be built", spec.name)
        return _fallback(spec, key, f"request: {e}")

    primary, retry = default_model(), fallback_model()
    attempts = [primary] + ([retry] if retry else [])
    errors: list[str] = []
    for i, model in enumerate(attempts):
        remaining = TOTAL_TIMEOUT_S - (time.monotonic() - started)
        if i == 0:
            budget = remaining * PRIMARY_SHARE if retry else remaining
        else:
            budget = remaining
            if budget < MIN_RETRY_S:
                errors.append(f"{model}: no time left for a retry")
                break
        request = Request(model=model, system=system, content=content, schema=schema,
                          effort=spec.effort, max_tokens=spec.max_tokens, timeout=budget)
        outcome = _attempt(spec, request, transport)
        if isinstance(outcome, AIResult):
            return replace(outcome, key=key, fallback_used=i > 0)
        errors.append(f"{model}: {outcome}")
        log.warning("AI %s failed on %s: %s", spec.name, model, outcome)
    return _fallback(spec, key, "; ".join(errors))


def _attempt(spec: actions.Action, request: Request, transport: Transport) -> AIResult | str:
    """One model call. Returns the result, or a short reason why it failed."""
    try:
        reply = transport(request)
    except NoApiKey:
        return "no API key"
    except anthropic.APITimeoutError:
        return "timeout"
    except anthropic.APIStatusError as e:
        return f"API error {e.status_code}"
    except anthropic.APIConnectionError:
        return "connection error"
    except Exception as e:  # never raise to the caller: the template is always the way out
        log.exception("AI %s: unexpected transport error", spec.name)
        return f"{type(e).__name__}: {e}"
    if reply.stop_reason == "refusal":
        return "refusal"
    if reply.stop_reason == "max_tokens":
        return "output cut at max_tokens"
    if reply.stop_reason not in (None, "end_turn"):  # parse JSON only on a normal end of turn
        return f"unexpected stop_reason {reply.stop_reason}"
    try:
        data = _validate(spec.name, reply.text)
    except (json.JSONDecodeError, pydantic.ValidationError) as e:
        return f"invalid output: {str(e).splitlines()[0]}"
    return AIResult(ok=True, action=spec.name, data=data, key="", model=reply.model or request.model)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(prog="python -m app.ai.client")
    parser.add_argument("command", choices=["export"], help="export: write app.ai_cache to a JSON file")
    parser.add_argument("path", nargs="?", default=str(CACHE_FILE))
    args = parser.parse_args()
    print(f"{export_cache(args.path)} wpisów zapisano w {args.path}")
