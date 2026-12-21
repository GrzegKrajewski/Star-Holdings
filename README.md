# Remonty

A proof of concept for running the renovation projects of wspólnoty: projects built from presets on a Kanban board, AI drafts that wait for a person's click, and code that computes the money. It serves a 10-minute demo. The specification is [docs/APP_SPEC.md](docs/APP_SPEC.md); the build plan and its decisions are in [docs/PLAN.md](docs/PLAN.md). All data is synthetic.

## Run locally

Needs Python 3.12 (`uv` installs it) and a `.env` filled in from `.env.example`.

```bash
uv venv --python 3.12 .venv
uv pip install -r requirements-dev.txt
python -m db.seed --reset          # builds crm, app and audit and the seven demo projects; deletes all demo data
uvicorn app.main:app --reload
```

Demo helpers:

```bash
python -m demo.make_documents      # the synthetic offers (PDF) and KSeF invoices (XML) in demo/dokumenty/
python -m demo.inject_offers       # puts the three contractor offers into the demo inbox (IMAP APPEND)
python -m app.ai.client export     # saves the AI cache to demo/ai_cache.json, which the reset restores
```

Run the commands with the virtualenv active, or call `.venv/Scripts/python` (Windows) or `.venv/bin/python`. Open http://127.0.0.1:8000 and log in as `admin`, `Bolek` or `Lolek`, password `123`.

## Tests

```bash
pytest                    # unit and route tests, no database
RUN_DB_TESTS=1 pytest     # also the database tests, which reset the demo data
```

## Hosting on Render

One web service built from this GitHub repository. Every push to the branch redeploys.

| Setting | Value |
| --- | --- |
| Branch | `poc-ui` |
| Region | Frankfurt (closest Render region to the Supabase project in eu-west-1) |
| Runtime | Python 3 |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |
| Environment variables | `PYTHON_VERSION=3.12.10`, plus every variable in `.env.example`: `DATABASE_URL`, `SESSION_SECRET`, `ANTHROPIC_API_KEY`, `AI_DEFAULT_MODEL`, `AI_FALLBACK_MODEL`, `AI_MODE`, `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `ALLOWED_EMAIL_PATTERN` |

A free instance sleeps when idle: open the link a few minutes before the demo.

## Built

- Phase 1: FastAPI skeleton; the `crm`, `app` and `audit` schemas and the demo reset; audit trigger on every table, no hard deletes, append-only events and audit log; login for admin, Bolek and Lolek; the black top bar with five tabs; `/health`.
- Phase 2: presets, Nowy projekt, the Kanban derived from the steps on the demo clock, the project view with stages, steps, files, comments, history, step editing, owners and blocking; the synthetic CRM.
- Phase 3: Start, Dane (search, card, `dane_podglad`), Opcje (demo clock, AI mode, mail, reset), Instrukcja; the seven demo projects.
- Phase 4: email through the demo Gmail (SMTP, IMAP, allowlist), synthetic offers and KSeF invoices, the offer injector.
- Phase 5: one AI wrapper (structured output, cache with three modes, Haiku with a Sonnet retry, outcome log), eight Polish prompts, the AI draft box; the cache for the demo script in `demo/ai_cache.json`.
- Phase 6: scope and cost from the register with the discrepancy flag, Załącznik nr 1 PDF, readiness per lokal, accepted m², KSeF import and matching, the rozdzielnik with four eyes and XLSX.
- Phase 7: `python -m demo.rehearse` plays the demo script through the app (23 checks), live and in `cache_only` without an API key.

## Engineering next

- Schema migrations instead of drop-and-rebuild, before any real data.
- CSRF tokens on forms; the demo relies on `SameSite=Lax` session cookies.
- Rate limiting on the login form.
- Starlette's test client now prefers `httpx2` over `httpx`; switch when convenient.
- Mail threads per project, the Gmail API with OAuth, and background inbox polling.
- Store each offer's lines against the project's bill of quantities (`app.pozycja`) instead of the offer JSON.

## MCP

The app is also an MCP server (Model Context Protocol), so an AI assistant such as Claude Code or Claude Desktop can read the projects. The endpoint is `/mcp` (streamable HTTP, stateless); every request needs `Authorization: Bearer <MCP_TOKEN>`. Without `MCP_TOKEN` the endpoint answers 503 and Opcje shows MCP as off. Code: `app/mcp_server.py`.

| Tool | What it does |
| --- | --- |
| `lista_projektow` | Every live project: code, name, Kanban column, note, owner, progress |
| `projekt(kod)` | One project: stages with status and progress, steps with number (e.g. 1.2), type, track, status, owner, due date, overdue flag |
| `zalegle_kroki(limit=5)` | Open steps past their due date on the demo clock, most overdue first |
| `dodaj_komentarz(kod, krok_nr, tresc)` | The only write: a comment on a step, as actor `mcp`, with an event in Historia |

No tool returns owners' or residents' personal data.

Connect Claude Code (set `MCP_TOKEN` in Render first):

```bash
claude mcp add --transport http star-holdings https://star-holdings.onrender.com/mcp --header "Authorization: Bearer <MCP_TOKEN>"
```

Locally use `http://127.0.0.1:8000/mcp` and the `MCP_TOKEN` from `.env`.
