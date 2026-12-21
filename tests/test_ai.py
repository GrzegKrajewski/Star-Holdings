"""The AI wrapper without network or database: a fake transport, an in-memory cache, a list for events."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from app.ai import actions, client
from app.ai.client import AIResult, MemoryCacheStore, Reply, Request

LETTER = {"temat": "Zapytanie ofertowe – remont balkonów", "tresc": "Szanowni Państwo,\n…\n{podpis}"}
INPUTS = {"projekt": {"kod": "WM-01", "nazwa": "Remont balkonów"},
          "zakres": {"piony": ["3", "4", "5"], "liczba_lokali": 24, "m2_razem": Decimal("123.45")}}


class FakeTransport:
    """Returns scripted replies (or raises scripted exceptions) in order and records each request."""

    def __init__(self, *outcomes: Reply | BaseException | dict[str, Any]) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[Request] = []

    def __call__(self, request: Request) -> Reply:
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        if isinstance(outcome, dict):
            return Reply(text=json.dumps(outcome, ensure_ascii=False), stop_reason="end_turn",
                         model=request.model)
        return outcome


@pytest.fixture(autouse=True)
def models(monkeypatch: pytest.MonkeyPatch) -> None:
    """Known model settings, and no key: nothing here may reach the real API."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("AI_DEFAULT_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("AI_FALLBACK_MODEL", "claude-sonnet-5-5")
    monkeypatch.delenv("CLAUDE_MODEL", raising=False)


def run(transport: FakeTransport, store: MemoryCacheStore, mode: str = "cache_first",
        events: list[dict[str, Any]] | None = None, **kw: Any) -> AIResult:
    log = events if events is not None else []
    return client.run(
        kw.pop("action", "zapytanie_ofertowe"), kw.pop("inputs", INPUTS), mode=mode,
        transport=transport, store=store, projekt_id=kw.pop("projekt_id", 7), krok_id=11,
        aktor="bolek", event_log=lambda p, k, a, dane: log.append({"p": p, "k": k, "a": a, **dane}),
        **kw,
    )


# --- Cache modes ---------------------------------------------------------------------------------


def test_cache_miss_calls_the_model_and_stores_the_answer() -> None:
    fake, store, events = FakeTransport(LETTER), MemoryCacheStore(), []
    result = run(fake, store, events=events)

    assert result.ok and result.data == LETTER and not result.from_cache
    assert result.model == "claude-haiku-5-5" and not result.fallback_used
    assert len(fake.requests) == 1
    stored = store.entries[result.key]
    assert stored["wynik"] == LETTER and stored["model"] == "claude-haiku-5-5"
    assert stored["akcja"] == "zapytanie_ofertowe"
    assert events == [{"p": 7, "k": 11, "a": "bolek", "akcja": "zapytanie_ofertowe",
                       "model": "claude-haiku-5-5", "z_pamieci": False, "ms": result.ms,
                       "model_zapasowy": False, "ok": True, "tryb": "cache_first"}]


def test_cache_first_hit_does_not_call_the_model() -> None:
    store, events = MemoryCacheStore(), []
    run(FakeTransport(LETTER), store)
    fake = FakeTransport()
    result = run(fake, store, events=events)

    assert result.ok and result.from_cache and result.data == LETTER
    assert fake.requests == []
    assert events[0]["z_pamieci"] is True and events[0]["model"] == "claude-haiku-5-5"


def test_live_mode_ignores_the_cache_and_refreshes_it() -> None:
    store = MemoryCacheStore()
    run(FakeTransport(LETTER), store)
    newer = {**LETTER, "tresc": "Nowa treść"}
    fake = FakeTransport(newer)
    result = run(fake, store, mode="live")

    assert len(fake.requests) == 1 and not result.from_cache
    assert store.entries[result.key]["wynik"] == newer


def test_cache_only_returns_the_cached_answer_without_a_key_or_a_call() -> None:
    store = MemoryCacheStore()
    run(FakeTransport(LETTER), store)
    fake = FakeTransport()
    result = run(fake, store, mode="cache_only")

    assert result.ok and result.from_cache and result.data == LETTER
    assert fake.requests == []


def test_cache_only_miss_returns_the_template_without_a_call() -> None:
    fake = FakeTransport()
    result = run(fake, MemoryCacheStore(), mode="cache_only")

    assert not result.ok and result.message == "AI niedostępne – użyj szablonu"
    assert result.template and "{podpis}" in result.template
    assert set(result.data) == {"temat", "tresc"}
    assert fake.requests == []


def test_no_event_without_a_project() -> None:
    events: list[dict[str, Any]] = []
    run(FakeTransport(LETTER), MemoryCacheStore(), events=events, projekt_id=None)
    assert events == []


def test_a_stale_cache_entry_is_ignored() -> None:
    store = MemoryCacheStore()
    key = client.cache_key("zapytanie_ofertowe", INPUTS)
    store.put(key, "zapytanie_ofertowe", {"temat": "bez treści"}, "claude-haiku-5-5", "test")
    fake = FakeTransport(LETTER)
    result = run(fake, store)
    assert result.ok and not result.from_cache and len(fake.requests) == 1


# --- Failures and the fallback model -----------------------------------------------------------


def _timeout() -> anthropic.APITimeoutError:
    return anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.invalid/v1/messages"))


def _refusal(model: str) -> Reply:
    return Reply(text="", stop_reason="refusal", model=model)


@pytest.mark.parametrize(
    "bad",
    [
        Reply(text="to nie jest JSON", stop_reason="end_turn", model="claude-haiku-5-5"),
        Reply(text='{"temat": "Brak treści"}', stop_reason="end_turn", model="claude-haiku-5-5"),
        Reply(text='{"temat": "a", "tresc": "b"', stop_reason="max_tokens", model="claude-haiku-5-5"),
        _refusal("claude-haiku-5-5"),
        _timeout(),
        RuntimeError("boom"),
    ],
    ids=["not-json", "schema-mismatch", "max-tokens", "refusal", "timeout", "exception"],
)
def test_failures_give_the_polish_template_and_nothing_is_cached(
        bad: Reply | BaseException, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_FALLBACK_MODEL", "")
    store, events = MemoryCacheStore(), []
    result = run(FakeTransport(bad), store, events=events)

    assert not result.ok
    assert result.message == "AI niedostępne – użyj szablonu"
    assert result.template == actions.ACTIONS["zapytanie_ofertowe"].template
    assert result.error
    assert store.entries == {}
    assert events[0]["ok"] is False and events[0]["model"] is None


def test_default_model_failure_retries_on_the_fallback_model() -> None:
    fake, store, events = FakeTransport(_timeout(), LETTER), MemoryCacheStore(), []
    result = run(fake, store, events=events)

    assert [r.model for r in fake.requests] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
    assert result.ok and result.data == LETTER
    assert result.model == "claude-sonnet-5-5" and result.fallback_used
    assert store.entries[result.key]["model"] == "claude-sonnet-5-5"
    assert events[0]["model"] == "claude-sonnet-5-5" and events[0]["model_zapasowy"] is True


def test_invalid_output_also_retries_on_the_fallback_model() -> None:
    bad = Reply(text='{"temat": 1}', stop_reason="end_turn", model="claude-haiku-5-5")
    fake = FakeTransport(bad, LETTER)
    result = run(fake, MemoryCacheStore())
    assert result.ok and result.fallback_used and len(fake.requests) == 2


def test_both_models_failing_gives_the_template() -> None:
    fake = FakeTransport(_refusal("claude-haiku-5-5"), RuntimeError("down"))
    result = run(fake, MemoryCacheStore())
    assert not result.ok and len(fake.requests) == 2
    assert "claude-haiku-5-5: refusal" in (result.error or "")


@pytest.mark.parametrize("fallback", ["", "claude-haiku-5-5"])
def test_no_retry_without_a_distinct_fallback_model(
        fallback: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_FALLBACK_MODEL", fallback)
    fake = FakeTransport(_timeout(), LETTER)
    result = run(fake, MemoryCacheStore())
    assert not result.ok and len(fake.requests) == 1


def test_the_60_second_budget_is_split_between_the_two_models(
        monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(client.time, "monotonic", lambda: clock[0])

    class SlowTimeout(FakeTransport):
        def __call__(self, request: Request) -> Reply:
            if not self.requests:
                clock[0] += request.timeout  # the first model uses its whole share, then times out
            return super().__call__(request)

    fake = SlowTimeout(_timeout(), LETTER)
    result = run(fake, MemoryCacheStore())
    first, second = (r.timeout for r in fake.requests)
    assert first == pytest.approx(36.0)
    assert second == pytest.approx(24.0)
    assert result.ok and result.fallback_used


def test_no_retry_when_too_little_time_is_left(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(client.time, "monotonic", lambda: clock[0])

    class VerySlow(FakeTransport):
        def __call__(self, request: Request) -> Reply:
            clock[0] += 55.0
            return super().__call__(request)

    fake = VerySlow(_timeout(), LETTER)
    result = run(fake, MemoryCacheStore())
    assert not result.ok and len(fake.requests) == 1
    assert "no time left" in (result.error or "")


def test_without_a_fallback_model_the_default_gets_the_whole_budget(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_FALLBACK_MODEL", "")
    fake = FakeTransport(LETTER)
    run(fake, MemoryCacheStore())
    assert fake.requests[0].timeout == pytest.approx(60, abs=0.5)


def test_live_mode_without_a_key_gives_the_template(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real transport refuses before building a client, so no request leaves the machine."""
    monkeypatch.setenv("AI_FALLBACK_MODEL", "")
    result = client.run("przypomnienie", {"piony": ["3"]}, mode="live",
                        transport=client.AnthropicTransport(), store=MemoryCacheStore())
    assert not result.ok and result.error and "no API key" in result.error


def test_model_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_DEFAULT_MODEL")
    assert client.default_model() == "claude-haiku-5-5"
    monkeypatch.setenv("CLAUDE_MODEL", "claude-sonnet-5-5")
    assert client.default_model() == "claude-sonnet-5-5"
    assert client.fallback_model() is None  # equal to the default
    monkeypatch.setenv("AI_DEFAULT_MODEL", "claude-haiku-5-5")
    assert client.default_model() == "claude-haiku-5-5"
    assert client.fallback_model() == "claude-sonnet-5-5"


# --- Cache keys --------------------------------------------------------------------------------


def test_cache_key_ignores_dict_order() -> None:
    a = {"x": 1, "y": {"b": [1, 2], "a": "ż"}, "kwota": Decimal("10.50")}
    b = {"kwota": Decimal("10.50"), "y": {"a": "ż", "b": [1, 2]}, "x": 1}
    assert client.cache_key("rozbieznosci", a) == client.cache_key("rozbieznosci", b)
    assert client.cache_key("rozbieznosci", a).startswith("rozbieznosci:")


def test_cache_key_depends_on_action_inputs_and_pdf_bytes() -> None:
    pdf_a, pdf_b = b"%PDF-1.4 oferta A", b"%PDF-1.4 oferta B"
    base = client.cache_key("analiza_skrzynki", INPUTS, [("a.pdf", pdf_a)])
    assert base == client.cache_key("analiza_skrzynki", INPUTS, [("a.pdf", pdf_a)])
    assert base != client.cache_key("analiza_skrzynki", INPUTS, [("a.pdf", pdf_b)])
    assert base != client.cache_key("analiza_skrzynki", INPUTS)
    assert base != client.cache_key("analiza_skrzynki", {**INPUTS, "x": 1}, [("a.pdf", pdf_a)])
    assert base.split(":")[1] == client.cache_key("podsumowanie_ofert", INPUTS,
                                                  [("a.pdf", pdf_a)]).split(":")[1]


def test_cache_key_does_not_depend_on_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    store = MemoryCacheStore()
    run(FakeTransport(LETTER), store)
    monkeypatch.setenv("AI_DEFAULT_MODEL", "claude-sonnet-5-5")
    fake = FakeTransport()
    result = run(fake, store)
    assert result.from_cache and fake.requests == []


# --- Actions, prompts, schemas -------------------------------------------------------------------


def test_eight_actions_with_their_step_types() -> None:
    assert {n: a.step_type for n, a in actions.ACTIONS.items()} == {
        "zapytanie_ofertowe": "zapytanie", "analiza_skrzynki": "oferty",
        "podsumowanie_ofert": "oferty", "rozbieznosci": "zakres", "pismo_umowa": "umowa",
        "ogloszenie": "komunikat", "przypomnienie": "komunikat", "notatka_faktura": "faktura",
    }


@pytest.mark.parametrize("name", sorted(actions.ACTIONS))
def test_prompt_schema_and_template_for_each_action(name: str) -> None:
    spec = actions.ACTIONS[name]
    prompt = client.load_prompt(name)
    assert prompt.strip() and "Dane wejściowe" in prompt
    schema = client.output_schema(name)
    assert schema["type"] == "object" and schema["additionalProperties"] is False
    text = json.dumps(schema)
    # API limits: at most 16 union-typed parameters, 24 optional ones; we use 1 and 0.
    assert text.count('"anyOf"') <= 1
    assert spec.output.model_validate(spec.fallback)
    assert spec.template.strip()


def test_offer_numbers_are_dot_decimal_strings_and_blanks_become_none() -> None:
    pages = {k: 0 for k in actions.StronyOferty.model_fields} | {"razem_netto": 2}
    offer = actions.Oferta.model_validate({
        "firma": "Balkon-Bud Sp. z o.o.", "nip": "", "data": "2027-05-10", "waznosc": "30 dni",
        "pozycje": [{"opis": "Naprawa płyty", "jm": "m²", "ilosc": "41,5",
                     "cena_jedn_netto": "1 234,50", "pion": "3", "strona": 1}],
        "cena_m2_plyty": "1234.50", "razem_netto": "51231.75", "vat": "", "razem_brutto": "",
        "termin_realizacji": "", "gwarancja_lat": 0, "uwagi": "", "strony": pages,
    })
    assert offer.nip is None and offer.vat is None and offer.gwarancja_lat is None
    assert offer.pozycje[0].ilosc == "41.5" and offer.pozycje[0].cena_jedn_netto == "1234.50"
    assert Decimal(offer.pozycje[0].cena_jedn_netto) == Decimal("1234.50")
    assert offer.strony.razem_netto == 2 and offer.strony.vat is None
    # What the cache stores validates again unchanged.
    assert actions.Oferta.model_validate(offer.model_dump(mode="json")) == offer
    with pytest.raises(ValueError):
        actions.Oferta.model_validate({**offer.model_dump(mode="json"), "razem_netto": "około 5 tys."})


def test_inbox_triage_end_to_end_with_a_pdf() -> None:
    offer = {
        "firma": "Balkon-Bud", "nip": "5250000000", "data": "2027-05-10", "waznosc": "30 dni",
        "pozycje": [], "cena_m2_plyty": "350.00", "razem_netto": "", "vat": "", "razem_brutto": "",
        "termin_realizacji": "6 tygodni", "gwarancja_lat": 5, "uwagi": "",
        "strony": {k: 1 for k in actions.StronyOferty.model_fields},
    }
    reply = {"emaile": [{"indeks": 0, "projekt_kod": "WM-01", "krok_nr": "1.3",
                         "krok_nazwa": "Oferty wykonawców", "rodzaj": "Oferta",
                         "firma": "Balkon-Bud", "uzasadnienie": "Oferta w odpowiedzi na zapytanie.",
                         "oferta": offer}]}
    fake = FakeTransport(reply)
    result = run(fake, MemoryCacheStore(), action="analiza_skrzynki",
                 inputs={"emaile": [{"indeks": 0, "zalaczniki": ["oferta.pdf"]}]},
                 documents=[("oferta.pdf", b"%PDF-1.4 synthetic")])

    assert result.ok
    email = result.data["emaile"][0]
    assert email["rodzaj"] == "oferta" and email["oferta"]["razem_netto"] is None
    content = fake.requests[0].content
    assert content[0]["type"] == "document" and content[0]["title"] == "oferta.pdf"
    assert content[0]["source"]["media_type"] == "application/pdf"
    assert content[-1]["type"] == "text" and "oferta.pdf" in content[-1]["text"]
    assert fake.requests[0].effort == "medium"


def test_fill_placeholders() -> None:
    text = "Szanowny {imie_nazwisko}, lokal {numer_lokalu}.\n{podpis}\n{inne}"
    filled = actions.fill_placeholders(text, {"imie_nazwisko": "Jan Testowy", "podpis": "Bolek Mazur"})
    assert filled == "Szanowny Jan Testowy, lokal {numer_lokalu}.\nBolek Mazur\n{inne}"


# --- The SDK request, through a fake Anthropic client ----------------------------------------------


class FakeMessages:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def create(self, **params: Any) -> Any:
        self.calls.append(params)
        return self.response


def _sdk(response: Any) -> tuple[Any, FakeMessages]:
    messages = FakeMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def _response(text: str, model: str, stop_reason: str = "end_turn") -> Any:
    blocks = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)]
    return SimpleNamespace(content=blocks, stop_reason=stop_reason, model=model)


def _request(model: str) -> Request:
    return Request(model=model, system="prompt", content=client.build_content({"a": 1}, []),
                   schema=client.output_schema("przypomnienie"), effort="low", max_tokens=16000,
                   timeout=36.0)


def test_sdk_request_for_haiku_uses_structured_output_and_no_server_fallback() -> None:
    sdk, messages = _sdk(_response(json.dumps(LETTER), "claude-haiku-5-5"))
    reply = client.AnthropicTransport(sdk)(_request("claude-haiku-5-5"))

    params = messages.calls[0]
    assert params["output_config"]["format"]["type"] == "json_schema"
    assert params["output_config"]["effort"] == "low"
    assert params["timeout"] == 36.0 and params["system"] == "prompt"
    assert params["messages"][0]["role"] == "user"
    for absent in ("temperature", "top_p", "top_k", "thinking", "fallbacks", "betas", "tool_choice"):
        assert absent not in params
    assert reply == Reply(text=json.dumps(LETTER), stop_reason="end_turn", model="claude-haiku-5-5")


def test_sdk_request_for_sonnet_turns_on_server_side_fallbacks() -> None:
    sdk, messages = _sdk(_response("{}", "claude-sonnet-5", "end_turn"))
    reply = client.AnthropicTransport(sdk)(_request("claude-sonnet-5-5"))
    assert messages.calls[0]["fallbacks"] == "default"
    assert messages.calls[0]["betas"] == ["server-side-fallback-2026-07-01"]
    assert reply.model == "claude-sonnet-5"  # a server-side fallback answered


def test_the_real_sdk_accepts_the_request_offline() -> None:
    """The installed SDK serialises our call; a mock HTTP transport answers, so no socket opens."""
    seen: dict[str, Any] = {}

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen["body"], seen["beta"] = json.loads(req.content), req.headers.get("anthropic-beta")
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": seen["body"]["model"],
            "content": [{"type": "thinking", "thinking": "", "signature": "sig"},
                        {"type": "text", "text": json.dumps(LETTER)}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}})

    sdk = anthropic.Anthropic(api_key="test", base_url="https://api.invalid", max_retries=0,
                              http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    fake_pdf = [("oferta.pdf", b"%PDF-1.4")]
    result = client.run("analiza_skrzynki", {"emaile": []}, documents=fake_pdf, mode="live",
                        transport=client.AnthropicTransport(sdk), store=MemoryCacheStore())
    # LETTER is not a valid triage answer: both models answered, both were rejected by validation.
    assert not result.ok and "invalid output" in (result.error or "")
    body = seen["body"]  # the last request: the fallback model, with server-side fallbacks
    assert body["model"] == "claude-sonnet-5-5" and body["fallbacks"] == "default"
    assert seen["beta"] == "server-side-fallback-2026-07-01"
    assert body["output_config"]["format"]["schema"] == client.output_schema("analiza_skrzynki")
    assert body["messages"][0]["content"][0]["source"]["data"] == "JVBERi0xLjQ="
    assert "temperature" not in body and "thinking" not in body


# --- Outcomes and export -------------------------------------------------------------------------


def test_record_outcome_logs_the_persons_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    logged: list[tuple[Any, ...]] = []
    monkeypatch.setattr(client.events, "log_event",
                        lambda *a, **kw: logged.append((a, kw)) or 1)
    client.record_outcome("conn", 7, 11, "ogloszenie", "edited", "lolek")  # type: ignore[arg-type]
    (args, kw), = logged
    assert args == ("conn", 7, "ai_wynik", "lolek")
    assert kw["dane"] == {"akcja": "ogloszenie", "wynik": "edited"} and kw["krok"] == 11
    with pytest.raises(ValueError):
        client.record_outcome("conn", 7, 11, "ogloszenie", "maybe", "lolek")  # type: ignore[arg-type]


def test_export_cache_writes_what_the_seed_restores(tmp_path: Any) -> None:
    store = MemoryCacheStore()
    run(FakeTransport(LETTER), store)
    target = tmp_path / "demo" / "ai_cache.json"
    assert client.export_cache(target, store) == 1
    (row,) = json.loads(target.read_text(encoding="utf-8"))
    assert set(row) == {"klucz", "akcja", "wynik", "model", "utworzono"}
    assert row["wynik"] == LETTER and row["model"] == "claude-haiku-5-5"
