# Remonty POC: instructions for Claude Code

The full specification is @docs/APP_SPEC.md. Read it before any change. Context documents are in `docs/context/`; when they disagree with APP_SPEC, APP_SPEC wins.

## What this is

A web app for running wspólnota renovation projects. It is a proof of concept for a 10-minute live demo. Simple beats complete; anything outside the demo script (APP_SPEC section 14) gets the thinnest version or none.

## Commands

- Install: `uv venv --python 3.12 .venv`, then `uv pip install -r requirements-dev.txt`
- Run locally: `uvicorn app.main:app --reload`
- Tests: `pytest` (no database); `RUN_DB_TESTS=1 pytest` also runs the database tests, which reset the demo data
- Reset and seed the demo database: `python -m db.seed --reset` (also Opcje → Resetuj demo)
- Make the synthetic documents: `python -m demo.make_documents`
- Put the demo offers into the inbox: `python -m demo.inject_offers`
- Save the AI cache for the demo (after a live run): `python -m app.ai.client export`

Keep this list current when commands change.

## Hard rules

- Server-rendered FastAPI, Jinja2 and HTMX. No single-page app, no frontend build step, no new framework without asking.
- All UI text in Polish. No subtitle where the label is enough.
- Money and areas in `Decimal`, rounded half-up to grosze at the end. Never floats. Cost, rozdzielnik, the Kanban rule and four eyes have unit tests that must pass before a commit.
- Every AI output is a draft. Nothing is sent, charged or marked signed without a user’s click.
- Every email recipient must match `ALLOWED_EMAIL_PATTERN`. Never weaken that check.
- Secrets live only in environment variables. Never commit `.env`, keys or passwords other than the demo’s `123`.
- Synthetic data only, with invented names. Never add real case data, the transcript or real people.
- Database: never DELETE, soft-delete instead. Every write sets `app.actor` and `app.reason` and pairs with an `app.zdarzenie` row. Schema changes go in the files the demo reset runs. Don’t change `crm` tables without asking.
- AI calls go only through `app/ai/client.py`. The model comes from `AI_DEFAULT_MODEL`, with `AI_FALLBACK_MODEL` tried once when a call fails; prompts live in `prompts/`.

## How to work

- Work in the phases of the kickoff prompt. At the end of each phase: run the tests, run the app, commit, push, and report in five lines or fewer (built, how to check, open questions). Then wait for “go”.
- Ask before deviating from APP_SPEC, adding a dependency it doesn’t list, or deleting anything.
- Keep `README.md` with two lists: Built and Engineering next.
