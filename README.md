# Star Holdings · Remonty

**One place to run every renovation project of a housing community (wspólnota), from the board's approval to the owners' charges.** Code computes every number, AI drafts the letters and reads the offers, and a named person confirms each step.

This is a proof of concept built for a 10-minute live demo. All data is synthetic.

| | |
| --- | --- |
| **What** | A web app for property administrators: projects on a Kanban board, steps from templates, documents, email, AI drafts, cost and cost allocation |
| **For whom** | Administrators who run balcony, façade or stairwell renovations across many buildings |
| **Status** | Working proof of concept: hosted, tested end to end, ready to demo |
| **Live demo** | https://star-holdings.onrender.com. Log in as `Bolek`, `Lolek` or `admin`; the password is `123` |
| **Language** | The interface is in Polish; this README and the code are in English |

---

## Why it matters

Today a renovation runs on email threads, spreadsheets and memory. The same flat numbers and balcony areas are retyped for the contract, the acceptance protocol and the final cost split. Mistakes surface at the end, when the owners are charged.

| Before | With Remonty |
| --- | --- |
| Scope and m² rebuilt by hand for each document | Flats and m² come once from the register and flow into the cost, the contract annex and the cost split |
| Offers compared by reading PDFs side by side | AI reads the offers; code builds the comparison; areas that disagree with the register are flagged |
| Residents chased one by one during the works | One notice 2–4 weeks ahead, readiness recorded per flat, obstacles chased before the start |
| Cost split built in a spreadsheet and checked by a colleague | Computed to the grosz in code; a second administrator must approve it (four eyes, enforced by the app) |
| Status lives in people's heads | A board shows every project; a project idle for 5 days is flagged automatically |
| A new administrator learns by shadowing | Every step carries its goal and how to do it |

**Estimated effect.** These estimates come from the process analysis and should be measured in a pilot. Company work per project drops from about 20–70 hours to 15–44 hours. The time from acceptance to owners charged, open-ended today, targets under a week.

**Design principles**

- **Code for numbers, AI for language.** Money and areas are exact decimals, rounded half-up to the grosz at the end. AI never computes money.
- **Every AI output is a draft.** Nothing is sent, charged or signed without a person's click.
- **Change the centre, keep the edges.** Boards, contractors and residents keep email and paper. Invoices come from KSeF, and accounting gets a spreadsheet.
- **Everything leaves a trace.** Every change records who, what, when and why. Nothing is ever deleted.

---

## What it does

| Screen | What you see and do |
| --- | --- |
| **Start** | Headline numbers; my tasks, filtered by person or by "requires action"; items waiting for approval; recent changes; the five most overdue steps |
| **Projekty** | A Kanban board with four columns: not started, in progress, blocked, finished. Columns follow from the steps; cards are never dragged |
| **Project** | The template's stages and their steps. Each step is one card (goal, how to do it, files, comments, history) with up to four building blocks (see below) |
| **Dane** | Portfolio numbers (flats, buildings, m²) and an instant lookup of any owner or company: phone, email, address, bank account |
| **Opcje** | Demo clock, AI mode, mail mode (Gmail or the simulated mailbox), email status, AI assistant access (MCP), users, reset |
| **Instrukcja** | A how-to guide in Polish, including the demo script |
| **Demo menu** (bottom right) | One click each to put offers in the inbox, check the inbox, send a test email, test the AI connection, open the demo project, or reset the demo |

**Step blocks.** A step switches on up to four blocks in its template, so a new process is a YAML file, not new code (`docs/BLOCKS.md`):

| Block | What it does |
| --- | --- |
| Fields | A few named values on the step: resolution number, owners' share, chosen offer, amount, date |
| Email | To the board, companies from the register, the chosen contractor, the inspector or the owners (BCC); AI or a plain template drafts it, a person sends it; optional Annex no. 1 or stairwell PDF. Replies can be **offers** (inbox, AI triage, comparison computed in code) or **signed copies** (done when every party's copy is in); a contract can also be **signed in person** (scan, date, place) |
| Flats list | One table of the project's flats with chosen columns: register m², cost from the chosen offer (discrepancies flagged), agreed m², readiness, accepted m², vote (weighted by udział, with channel and date) |
| Settlement | KSeF XML matched to the contract (±1%), cost split per flat to the grosz, four-eyes approval, XLSX for accounting |

Three templates: **Remont**, **Remont z inspektorem** and **Uchwała właścicieli** (a different process built from the same blocks). "Dodaj wykonawcę" copies the contractor track as Wykonawca B, C, … Steps can be added (with blocks), edited, removed or skipped per project.

---

## How AI is used

- **Eight actions**, each with a fixed output schema: inquiry, inbox triage, offer summary, discrepancy email, contract cover letter, resident notice, reminder, invoice note.
- **Drafts, not decisions.** Every result opens in a "Szkic AI" box with Wyślij (send), Edytuj (edit) and Odrzuć (reject). The app logs whether the person accepted, edited or rejected it.
- **No personal data in prompts.** Drafts use placeholders such as `{imie_nazwisko}` (full name), which the app fills in after the AI call.
- **Models.** Claude Haiku 5.5 answers first. If it fails, Claude Sonnet 5.5 is tried once. If both fail, an editable template appears ("AI niedostępne – użyj szablonu").
- **A cache with three modes:** live, cache first (the default) and cache only. The demo's AI answers are stored in the repository, so the whole demo runs with no API key and no cost.
- **Access for AI assistants (MCP).** AI assistants such as Claude can connect to the app, read projects, steps and overdue items, and add a comment. No owner's personal data is exposed.

---

## Architecture

```mermaid
flowchart LR
    U["Administrator<br/>(browser)"] -->|"HTML + HTMX"| W

    subgraph Render["Render · one web service"]
        W["FastAPI app<br/>Jinja2 templates"]
        AI["app/ai/client.py<br/>one AI wrapper"]
        M["app/money.py<br/>cost and cost split"]
        D["app/docs_out.py<br/>PDF and XLSX"]
        MCP["/mcp<br/>MCP server"]
    end

    W --> M
    W --> D
    W --> AI
    W --> DB[("Supabase Postgres<br/>crm · app · audit")]
    AI -->|"structured output"| C["Claude API<br/>Haiku 5.5, Sonnet 5.5"]
    AI --> DB
    W -->|"SMTP send · IMAP read"| G["Demo Gmail inbox"]
    A["AI assistant<br/>e.g. Claude"] -->|"bearer token"| MCP
    MCP --> DB
```

| Layer | Choice | Why |
| --- | --- | --- |
| Web | FastAPI, server-rendered Jinja2, HTMX, one stylesheet | No frontend build step; fast to change; works the same locally and hosted |
| Data | PostgreSQL on Supabase, in three schemas | `crm`: the register (communities, buildings, flats, owners, contractors). `app`: projects, steps, offers, contracts, invoices, cost splits, messages, events. `audit`: every change |
| AI | Anthropic SDK behind one wrapper | One place for model choice, schemas, cache, logging and fallbacks |
| Documents | fpdf2 (PDF), openpyxl (XLSX) | The contract annex, the stairwell notice and the cost split for accounting |
| Email | Python `smtplib` and `imaplib` with a Gmail app password | Real sending and reading in the demo; every recipient must match an allowlist |
| Hosting | Render, one web service built from GitHub | Every push to the branch redeploys |

**Integrity rules enforced by the database.** Every write records the acting user and the reason. An audit trigger stores the old and the new row. Deletes are refused, so records are only marked as removed. Events and the audit log can only be added to.

**Repository layout**

```
app/            web app: routes, templates, static files, AI wrapper, money, documents, email, KSeF, MCP
app/bloki/      the four step blocks (pola, email, lista_lokali, rozliczenie) and their shared offer and money helpers
db/             schema files, the synthetic register, the demo projects, the reset
presets/        the three process templates (YAML, docs/BLOCKS.md)
prompts/        the eight AI prompts (Polish)
demo/           synthetic offers and invoices, the offer injector, the demo rehearsal, the AI cache
docs/           the specification, the build plan and its decisions, context documents
tests/          unit, route and database tests
```

---

## Getting started

**Run locally.** You need Python 3.12; `uv` installs it.

```bash
uv venv --python 3.12 .venv
uv pip install -r requirements-dev.txt
cp .env.example .env               # then fill it in (see below)
python -m db.seed --reset          # builds the database and the demo projects; deletes all demo data
uvicorn app.main:app --reload      # http://127.0.0.1:8000
```

Run the commands with the virtual environment active, or call `.venv/Scripts/python` (Windows) or `.venv/bin/python`.

**Configuration.** Set these in `.env` locally, or under Environment variables on Render.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | The Supabase session pooler connection string |
| `SESSION_SECRET` | Signs the login cookie (any long random string) |
| `ANTHROPIC_API_KEY` | The Claude API key (optional in cache-only mode) |
| `AI_DEFAULT_MODEL`, `AI_FALLBACK_MODEL` | `claude-haiku-5-5` and `claude-sonnet-5-5` |
| `AI_MODE` | `live`, `cache_first` (the default) or `cache_only` |
| `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` | The demo inbox and its app password |
| `ALLOWED_EMAIL_PATTERN` | A regular expression every recipient must match, such as the demo inbox and its plus-addresses |
| `MCP_TOKEN` | The bearer token for the MCP endpoint; MCP is off without it |

**Host on Render.** Create one web service from this repository:

| Setting | Value |
| --- | --- |
| Branch | `poc-ui` |
| Region | Frankfurt, the closest to the Supabase project in eu-west-1 |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |
| Environment variables | `PYTHON_VERSION=3.12.10`, plus the variables above |

**Connect an AI assistant (MCP).** The endpoint is `/mcp`. Every request needs `Authorization: Bearer <MCP_TOKEN>`. For Claude Code:

```bash
claude mcp add --transport http star-holdings https://star-holdings.onrender.com/mcp --header "Authorization: Bearer <MCP_TOKEN>"
```

Locally, use `http://127.0.0.1:8000/mcp` and the `MCP_TOKEN` from `.env`.

| MCP tool | What it does |
| --- | --- |
| `lista_projektow` | Every live project with its column, owner and progress |
| `projekt(kod)` | One project's stages and steps, with status, owner and due date |
| `zalegle_kroki(limit)` | Open steps past their due date, most overdue first |
| `dodaj_komentarz(kod, krok_nr, tresc)` | Adds a comment to a step; this is the only write |

---

## Running the demo

**Demo data.** The reset builds seven projects on the demo clock (17 May 2027), each with the fields, files, emails, comments and history a real case would have by then (`docs/DEMO_CASES.md`):

| Project | Template | Column | Role in the demo |
| --- | --- | --- | --- |
| Lipowa 14, piony 3–5 | Remont z inspektorem | Zablokowane (no activity for 6 days) | The hero: board resolution in, inspector chosen by hand, contractor offers collected live |
| Grabowa 27, piony 1–2 | Remont z inspektorem | W toku | Works accepted, invoices in; the cost split is computed live |
| Jaśminowa 8, piony 1–5 | Remont | W toku | Contract signed by email; resident notice and readiness per flat |
| Uchwała nr 3/2027, Jaśminowa 8 | Uchwała właścicieli | W toku | Owners' vote on all 64 flats from the same blocks, 39 votes in |
| Sasanki 3, piony 1–3 | Remont | Zakończone | Every step done, from the resolution to the cost split paid |
| Sasanki 5, piony 1–6 | Remont | Zablokowane (by hand) | Waiting for the owners' resolution on financing |
| Lipowa 16, piony 1–4 | Remont + Wykonawca B | Nie rozpoczęte | Planned, with two contractor tracks |

**Before the demo.**

1. Open the link a few minutes early: a free Render instance sleeps when idle.
2. Demo menu → Resetuj demo. The reset also leaves the app demo-safe: AI on "Tylko pamięć" (stored answers only, no API call) and Poczta on "Skrzynka demo" (nothing goes to Gmail; sends are recorded, and the three offers arrive from local files). Opcje shows both and switches them back.
3. Log in as Bolek. Log in as Lolek in a second (InPrivate) window.

**The script: one happy path, Bolek's working day**

1. **Start:** my tasks, with Lipowa 14 step 1.2 overdue. Click it.
2. **Lipowa 14, step 1.2:** AI drafts the inquiry from the register; Wyślij to five companies.
3. **Check the inbox:** three offers arrive; Analizuj; Przypisz each: the comparison, pion 4 flagged, Fasadex cheapest.
4. **Step 1.3:** the AI summary goes to the board. **Step 1.4:** the board picks Fasadex.
5. **Projekty:** Lipowa 14 has moved to "W toku" (in progress). Open Grabowa 27: step 6.1 has two KSeF invoices matched to the contracts.
6. **Step 6.1:** Bolek computes the cost split; his own approval is refused.
7. **Lolek's window:** his Start shows the split waiting for him; he approves and clicks Przekaż do księgowości: the XLSX and both invoices go to the accounting office, and the step shows who, when and which files.
8. **Dane:** Fasadex's phone number.
9. **Other processes:** the owners' resolution runs on the same step card; Opcje lists the three templates.

**Rehearse it automatically.** `python -m demo.rehearse` resets the demo and plays these beats (and the older ones) through the app: 33 checks, every AI answer from the cache and every send in the simulated mailbox. `python -m demo.rehearse --na-zywo` does the same with real Gmail and the AI mode from the environment.

Other helpers:

```bash
python -m demo.make_documents      # rebuilds the synthetic offers, invoices and case documents
python -m demo.inject_offers       # puts the three offers into the demo inbox
python -m app.ai.client export     # saves the AI cache to demo/ai_cache.json, which the reset restores
```

---

## Quality

- 334 automated tests: unit tests for the status rules, cost, cost split and four eyes; route tests; and database tests against Supabase for the acceptance checks.
- The demo rehearsal passes 33 of 33 checks in the demo-safe modes (stored AI answers, simulated mailbox).
- The specification's 20 acceptance checks are covered by the tests and the rehearsal.

```bash
pytest                         # unit and route tests, no database
RUN_DB_TESTS=1 pytest          # also the database tests (they reset the demo data)
python -m demo.rehearse        # the demo script end to end
```

---

## Security and privacy

- Secrets live only in environment variables; `.env` is never committed.
- Every email recipient must match the allowlist, so the app can only write to the demo inbox and its plus-addresses.
- Where the host blocks outgoing SMTP (Render's free tier), the same message is put into the demo inbox by IMAP; the send record says which channel delivered it (`smtp`, `imap`, or `demo` for the simulated mailbox, which sends nothing).
- All people, companies and numbers are invented. No personal data goes into AI prompts or out through the MCP server.
- The database refuses deletes and keeps a full audit trail of every change.

## Known limitations

- **Sending email from the hosted app.** Render's free instances block outgoing mail ports. Reading the inbox works there. To send, run the app locally or use a paid instance.
- **Proof-of-concept scope.** There is no mobile layout, no notifications outside the Start page, no roles beyond four eyes, and no KSeF or accounting integration (files only).

---

## Built

- Phase 1: FastAPI skeleton; the `crm`, `app` and `audit` schemas and the demo reset; an audit trigger on every table, no hard deletes, an append-only event and audit log; login; the top bar with five tabs; `/health`.
- Phase 2: templates, new project, the Kanban derived from the steps on the demo clock, the project view with stages, steps, files, comments and history, step editing, owners and blocking; the synthetic register.
- Phase 3: Start, Dane, Opcje, Instrukcja; the demo projects.
- Phase 4: email through the demo Gmail (SMTP, IMAP, allowlist), synthetic offers and KSeF invoices, the offer injector.
- Phase 5: one AI wrapper (structured output, a cache with three modes, Haiku with a Sonnet retry, an outcome log), eight Polish prompts, the AI draft box; the demo's AI cache.
- Phase 6: scope and cost with the discrepancy flag, the Annex no. 1 PDF, readiness per flat, accepted m², KSeF import and matching, the cost split with four eyes and XLSX.
- Phase 7: the demo rehearsal (23 checks), live and cache-only.
- Feedback rounds: the Star Holdings look, an executive Start page, portfolio numbers and instant lookup in Dane, steps as building blocks (four blocks, three templates, Dodaj wykonawcę), the demo menu, the MCP server.
- Demo cases: seven fully populated projects built from the case plan (fields, files, emails, signatures, votes and history dated to the story), with the S3 cost split produced by the app's own export.

## Engineering next

- Sending email from the hosted app: a paid instance, or sending over HTTPS (the Gmail API or a transactional email service).
- Schema migrations instead of drop-and-rebuild, before any real data.
- Login roles, CSRF tokens, and rate limiting on the login form.
- Mail threads per project and background inbox polling.
- Store offer lines against the project's bill of quantities instead of the offer's JSON.
- A template editor; templates are YAML files today.
- KSeF and accounting integrations, e-signature, a resident portal.

The specification is [docs/APP_SPEC.md](docs/APP_SPEC.md); the build plan and every decision are in [docs/PLAN.md](docs/PLAN.md).
