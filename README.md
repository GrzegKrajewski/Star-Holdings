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

## Engineering next

- Schema migrations instead of drop-and-rebuild, before any real data.
- CSRF tokens on forms; the demo relies on `SameSite=Lax` session cookies.
- Rate limiting on the login form.
- Starlette's test client now prefers `httpx2` over `httpx`; switch when convenient.
