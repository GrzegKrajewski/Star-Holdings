# APP_SPEC: Remonty, POC v0

Owner: Grzegorz Krajewski · 21 Dec 2026 · Build specification for Claude Code

## 0. What we are building

A small web app in which an administrator at a property manager runs the renovation projects of wspólnoty. Each renovation is one project made from a preset. A Kanban board shows every project. AI drafts emails and reads offers; code computes money; a person confirms everything.

It is a proof of concept for a 10-minute live demo to Nava’s founders. Simple beats complete: if a feature is not in the demo script (section 14), build the thinnest version or skip it.

Rules of thumb:

- Server-rendered pages. No single-page app, no frontend build step.
- Polish UI. No subtitle or helper text where the label already says it. One idea per line or per box.
- Colour only for status (section 4).
- Every AI output is a draft that waits for a click. Nothing is sent, charged or marked signed without a person (P9).
- Money and areas are exact: `Decimal`, rounded to grosze at the end. Never floats.
- Synthetic data only, with invented names. No real case data in the repo or the database (NDA).

## 1. Sources and precedence

Context lives in `docs/context/`:

- `Balcony_Renovation_ToBe_Process_Map.md` and its short version: the process the app runs.
- `Renovation_Module_Functional_Document_v0.md`: capabilities F-01 to F-41, templates, data, configuration.
- `vava-remonty-integration.md`: the existing Supabase database, every table and view.
- `Nava_case___Tool_building_principles_v0_2.md`: principles P1–P12.
- The to-be and as-is diagrams.

**This spec wins when they disagree.** It changes the functional document in five places:

1. Email is live: the app sends through SMTP and reads through IMAP from one demo Gmail account. Every recipient must match `ALLOWED_EMAIL_PATTERN`. This replaces the Gmail handoff and upload-only intake (D6).
2. Offers: reading the inbox, extracting offers and comparing them are in v0 (D11; they were Later).
3. Steps become per-project instances, each with its own status and owner. Parallel work runs in tracks. This replaces the engine’s single current step derived from events (D10).
4. L1 stages are the six stages of the to-be map (D8).
5. The rozdzielnik’s rounding difference goes to `roznica_fundusz`, as the database already does (D9).

Everything else in the functional document stands: four eyes, rozdzielnik rules, readiness per lokal, the register as the source of lokale and m².

## 2. Stack and layout

- Python 3.12, FastAPI, Jinja2 templates, HTMX (vendored in `static/`), one CSS file.
- psycopg 3 with a small pool to Supabase Postgres.
- `anthropic` SDK; `fpdf2` for PDF with `DejaVuSans.ttf` for Polish letters; `openpyxl` for XLSX; `PyYAML`; `bcrypt`; `itsdangerous` for sessions. Email through stdlib `smtplib` and `imaplib`.
- Hosted on Render as one web service built from GitHub. It runs the same way locally with `uvicorn`.
- If the repo already has a web layer, Phase 0 reports it and asks before replacing it. The database, schema files, seed and CRM data stay.

Suggested layout:

```
app/
  main.py          routes
  db.py            pool and queries
  auth.py          login, session
  rules.py         step, stage and Kanban status; owners (pure functions, tested)
  money.py         cost and rozdzielnik (pure functions, tested)
  presets.py       load presets/*.yaml; create a project's steps
  ai/client.py     the one AI wrapper: model, cache, log
  ai/actions.py    the eight actions of section 8
  mail.py          SMTP send, IMAP fetch, allowlist
  docs_out.py      PDF and XLSX
  ksef.py          invoice XML parsing
  templates/  static/
presets/           the three presets (provided)
prompts/           one prompt file per AI action
db/                existing schema and seed, plus the additions of section 11
demo/              make_documents.py, inject_offers.py
tests/
```

## 3. Users and login

There are three users, each with password `123`, stored as bcrypt hashes in `app.uzytkownik`: **admin**, **Bolek** and **Lolek**. They all have the same rights. Bolek and Lolek are administrators linked to `crm.administrator` rows.

The app has a login page, a session cookie and a logout link. The only permission rule is four eyes: whoever computed a rozdzielnik cannot approve it (6.6).

## 4. Look and feel

- **Top bar:** black, full width, white text. “Remonty” on the left; tabs Start · Projekty · Dane · Instrukcja · Opcje; the user’s name and Wyloguj on the right. The active tab is underlined.
- **Body:** white, max width about 1200 px, system font at 14–15 px, generous spacing. Cards have a 1 px light border and 8 px radius. No shadows; no icons unless they replace a word.
- **Status colours,** used everywhere as chips and dots:

| Status | Colour |
| --- | --- |
| Nie rozpoczęty | grey #9E9E9E |
| W toku | blue #1E6FD9 |
| Zablokowany | amber #E0A100 |
| Zakończony | green #2E7D32 |
| Pominięty | light grey, struck through |

- **AI drafts** sit in a box with a light green left border and the label “Szkic AI”. Its buttons are Wyślij (or Zapisz), Edytuj and Odrzuć.
- A small grey “Dane syntetyczne” label sits in the footer.

## 5. Screens

### 5.1 Start

Three boxes, top to bottom, with no charts:

1. **Moje zadania:** open steps I own that are actionable (in progress, or not started with the previous step on its track done), sorted by due date. Each row shows the step, project, due date and status dot, and opens the step.
2. **Do zatwierdzenia:** what waits for my click. That is AI drafts I created and haven’t sent, rozdzielniki computed by someone else, and new emails not yet assigned, with a “Sprawdź skrzynkę” button.
3. **Ostatnie zmiany:** the last 10 events across my projects (who, what, project, when), plus projects that turned Zablokowany.

### 5.2 Projekty

A Kanban board with four columns: Nie rozpoczęte, W toku, Zablokowane, Zakończone. The column is derived (6.3) and never dragged.

Each card shows the project name, the wspólnota and building, the owner and progress such as “7/23”. In Zablokowane, the card adds “brak ruchu 6 dni” or the block reason. Clicking a card opens the project.

The “Nowy projekt” button opens a form:

- Wspólnota, building, piony (multi-select from the CRM), owner (default: me), planned start date.
- Start from a preset (the list in `presets/`) or from “Własny”: the six stages with no steps, filled by hand.
- After creation the project opens. The administrator can still add, delete or skip steps.

### 5.3 Project

**Header:** name, wspólnota, owner selector (6.4), status chip, progress, and Zablokuj / Odblokuj with a reason.

**Left column (about 30%):** the L1 stages of the project's template as a list (six for a renovation, four for an uchwała). Each shows its number, name, status dot and “done/total”. Only the selected stage expands to show its L2 steps: number, name, track tag (for example Wykonawca or Inspektor), owner initials and status dot. On load, the first stage with open steps is selected.

**Right column:** the selected step.

- Name, status chip, owner selector, due date and track. Who does it (zarząd, mieszkańcy, wykonawca, księgowość) shows when it isn’t the administrator.
- The step’s opis (“Cel kroku”, one line) and wskazówki (“Jak to zrobić”, bullets) from the template.
- The step’s blocks (6.7), in a fixed order: fields, email, lokale list, settlement. A step without blocks is a plain task.
- Pliki: upload, list, download.
- Komentarze: add and list.
- Historia: the step’s events, newest first (who, what, when, człowiek or AI).
- Buttons: Zakończ (opens an optional comment box), Pomiń (optional steps only; a reason is required), Cofnij (reopens the step).

**Editing steps:** a small “Edytuj kroki” toggle on the stage lets the administrator add a step below another (name, goal, how-to, track, optional and a minimal block config: fields, whom to email, AI draft or plain template, replies, list columns, settlement), change a step’s name, goal and how-to, delete a step that hasn’t started, or mark one optional. **Dodaj wykonawcę** in the header copies the Wykonawca track as Wykonawca B, C, … Every change is logged.

### 5.4 Dane

One search box over owners, lokale and companies, matching name, surname, lokal number, address, phone, email or NIP.

Results show as a table. For owners: Imię i nazwisko, Wspólnota, Adres lokalu, Telefon, E-mail, Rachunek, Udział, m² balkonu. For companies: Firma, NIP, Typ, Osoba kontaktowa, Telefon, E-mail.

Clicking a row opens a card with the same fields and three buttons: Zadzwoń (a `tel:` link), Napisz e-mail (opens a draft in the app) and Kopiuj. The tab reads `crm.v_lokal` and `crm.kontrahent` and writes nothing except a `dane_podglad` event per opened card (who looked at whose data).

### 5.5 Instrukcja

Renders `docs/instrukcja.md`, written in Polish. It covers what the app is, how a project flows, what each status means, the AI rules and the demo script. It stays an editable file.

### 5.6 Opcje

- Data demo (`zegar_demo`) and Dni bez ruchu do blokady (default 5).
- Tryb AI: Na żywo / Najpierw pamięć / Tylko pamięć (8.2).
- Poczta: connected or not, the demo address, Wyślij testowy e-mail, Sprawdź skrzynkę.
- Presety: the list with step counts. Read only; presets are files.
- Użytkownicy: the three users. Read only.
- Resetuj demo, with the confirmation inside the page, not in a browser dialog.

## 6. Rules

### 6.1 Step status

A step moves nie_rozpoczety → w_toku → zakonczony. Optional steps can also be pominiety.

- A step goes w_toku automatically at its first action (comment, file, AI draft, data entry) or through “Rozpocznij”.
- Zakończ sets zakonczony with an optional comment. Cofnij returns the step to w_toku.
- Every change writes an event.
- There is no hard gating: any step can be worked on. “Actionable” (5.1) only orders the to-do list.

### 6.2 Stage status (L1)

- Zakończony if all its steps are zakonczony or pominiety.
- Nie rozpoczęty if none has started.
- W toku otherwise.
- Amber if any step in it is past its due date.

### 6.3 Kanban column

Checked in this order:

1. **Zakończone:** every step is zakonczony or pominiety.
2. **Zablokowane:** the project is blocked by hand, or it has started and has had no event for more than N days on the demo clock. N is set in Opcje, default 5.
3. **Nie rozpoczęte:** no step has started.
4. **W toku:** everything else.

This is a pure function in `rules.py`, with unit tests.

### 6.4 Owners

- On creation, every step’s owner is the project’s owner.
- Changing one step’s owner changes only that step.
- Changing the project’s owner asks once: “Zmienić właściciela także w N krokach, które mają dotychczasowego właściciela?” with Tak and Nie.

### 6.5 Tracks, optional steps and presets

A preset lists stages and steps, and a step may carry a track (`tor`). Steps on different tracks run in parallel; within a track, the order is a suggestion. Optional steps can be skipped with a reason.

A project copies its preset’s steps at creation, so later preset edits don’t touch existing projects.

### 6.6 Four eyes

The rozdzielnik’s approver must be a different user from the one who computed it. This is enforced in code and tested. A blocked attempt shows “Zatwierdzić musi inna osoba niż ta, która liczyła.”

### 6.7 Step blocks

Every step is one card; its template switches on up to four blocks (full config in `docs/BLOCKS.md`):

| Block | What it does |
| --- | --- |
| pola | named fields saved on the step (text, number, percent, amount, date, or the chosen offer); a few fill the project (resolution, owners’ share, budget, start date) |
| email | an email to a role (zarząd, companies from the register, the chosen contractor, the inspector, owners in BCC), drafted by AI or from a plain template, optionally with Annex no. 1 or the stairwell PDF; replies can be offers (inbox, triage, comparison computed in code) or signed copies (done when every party’s copy is in), and a signing step can be signed in person instead (scan, date, place) |
| lista_lokali | one table of the project’s lokale with configurable columns: register m², cost from the chosen offer (discrepancies flagged), agreed m², readiness, accepted m², vote (totals weighted by udział); code computes every total |
| rozliczenie | KSeF invoices matched to the contracts, the rozdzielnik, four eyes, XLSX |

## 7. Templates

Three template files are provided in `presets/` (format: `docs/BLOCKS.md`):

- `remont.yaml`: Remont, one contractor. 19 steps.
- `remont_z_inspektorem.yaml`: Remont z inspektorem, contractor and inspector chosen in parallel. 23 steps.
- `uchwala.yaml`: Uchwała właścicieli, a second process from the same blocks: draft, board check, notice, votes per lokal, result. Four stages of its own; the project covers every lokal of the wspólnota. 7 steps.

A second contractor is not a template: “Dodaj wykonawcę” copies the Wykonawca track. Stage names come from the template. Each renovation step’s `mapa` field names the to-be step it belongs to.

## 8. AI

### 8.1 Actions

| Action | Step type | Input | Output | Person decides |
| --- | --- | --- | --- | --- |
| zapytanie_ofertowe | zapytanie | Scope from the register (piony, lokale count, m² total), dates, chosen companies | Email subject and body, with a price table to fill per item | Edits, then Wyślij to each company |
| analiza_skrzynki | oferty; also on Start | New emails: sender, subject, text, PDF attachments | Per email: project, step, kind (oferta, odpowiedź zarządu, pytanie mieszkańca, faktura, inne), company; for offers, the fields of 8.3 | Przypisz, Popraw or Ignoruj |
| podsumowanie_ofert | oferty | One track’s offers as fields | A short summary: cheapest per m², differences in scope, missing information, risks. The comparison table itself is computed in code. | Prześlij zarządowi: a prepopulated email with the table and summary, then Wyślij |
| rozbieznosci | zakres | The piony where the offer’s m² differ from the register | Email to the zarząd | Wyślij |
| pismo_umowa | umowa | Key terms and annex | Cover letter to the zarząd | Wyślij |
| ogloszenie | komunikat | Dates, piony, lokale, what to remove | Notice as email text, stairwell text (also as PDF) and app text | Wyślij (BCC to owners in scope) or Pobierz PDF |
| przypomnienie | komunikat | Lokale without an answer | Reminder email | Wyślij |
| notatka_faktura | faktura | The parsed invoice and the match result | Note to the zarząd | Wyślij |

No action computes money or decides alone. The contract’s annex and key terms come from code and a fixed template; AI writes letters, notices and summaries, never contract clauses.

The “agent” is honest: `analiza_skrzynki` proposes where each email belongs, and a person confirms it. Nothing runs on its own.

### 8.2 The wrapper

All actions go through one function, `ai.run(action, inputs)`:

- **Model** from `CLAUDE_MODEL`, default `claude-sonnet-5-5`; check the current model list in the Claude API docs. The key comes from `ANTHROPIC_API_KEY`.
- **Structured output:** a forced tool call with a JSON schema per action, validated before anything is shown.
- **PDFs** go in as document blocks, base64-encoded.
- **Prompts** live in `prompts/<action>.md`. Output is Polish, plain and formal; names, dates and numbers come only from the inputs.
- **Personal data:** drafts use placeholders such as `{imie_nazwisko}` and `{adres}`, which the app fills after the call. Email triage sees emails as received, which is acceptable only because all data is synthetic.
- **Cache:** the key is the action plus a hash of the inputs, stored in `app.ai_cache`. Three modes: `live`, `cache_first`, `cache_only`. Opcje overrides the environment value. Resetuj demo sets `cache_only` (no live call; a missing answer shows the plain template); Opcje switches it back.
- **Log:** every call writes an event (action, model, cached or live, milliseconds), and the person’s outcome (accepted, edited, rejected). This gives the edit rate.
- **Failure:** time out after 60 s and show “AI niedostępne – użyj szablonu” with an editable plain template.

### 8.3 Offer fields

`firma`, `NIP`, `data`, `waznosc`, `pozycje[{opis, jm, ilosc, cena_jedn_netto, pion}]`, `cena_m2_plyty`, `razem_netto`, `VAT`, `razem_brutto`, `termin_realizacji`, `gwarancja_lat`, `uwagi`, and for each value the page it came from. They are stored in `app.oferta` and `app.oferta_pozycja`.

## 9. Email

- One demo Gmail account with an app password.
  - **Send:** SMTP, `smtp.gmail.com:465` (SSL), then STARTTLS on 587. If both fail with a network error (some hosts block SMTP) and every recipient is the demo mailbox, the same message goes into its INBOX by IMAP APPEND; `app.wiadomosc.tryb` and the event record the channel (`smtp` / `imap`).
  - **Read:** IMAP, `imap.gmail.com:993`, INBOX, unread only. Mark each message read after import. Store it, with its headers, text and attachments (as `app.plik`), in `app.email_przychodzacy`.
- Every recipient must match `ALLOWED_EMAIL_PATTERN`, or the send is refused with a message.
- The demo parties’ emails in the seed are plus-addresses of the demo account (for example `remonty.demo+wykonawca1@gmail.com`), so every send lands in the demo inbox. Owners are `+lokal-lipowa14-12`, zarząd members `+zarzad-lipowa14-prezes`; the UI and the To header show “Name (role)”.
- Every sent message is stored in `app.wiadomosc` (status `przekazana`, mode `smtp`) and logged on its project and step.
- **Simulated mailbox** (Opcje → Poczta → Skrzynka demo, stored as `app.ustawienia.tryb_poczty = demo`; Resetuj demo switches it on). Wyślij builds and checks the message as usual but sends nothing; the record and the event say channel `demo`, and Historia shows “skrzynka demo, bez sieci”. Sprawdź skrzynkę receives, from `demo/dokumenty`, the three contractor offers that `demo/inject_offers.py` would put into Gmail, once an inquiry went out through this mailbox (or after Wstrzyknij 3 oferty); each set arrives once. The allowlist applies in both modes. Real Gmail stays the default outside the demo.
- `demo/inject_offers.py` puts three synthetic offer emails with PDF attachments into the demo INBOX through IMAP APPEND, “from” the contractors’ plus-addresses. The demo then doesn’t depend on email timing.
- There is no background polling: “Sprawdź skrzynkę” fetches on click.

## 10. Documents and money

- **Załącznik nr 1 (PDF):** lokale and m² per pion, unit price, cost per pion and in total.
- **Ogłoszenie (PDF):** the stairwell version of the notice.
- **Rozdzielnik (XLSX):** lokal, owner, accepted m², share %, amount in PLN, total, rounding difference, computed by, approved by, date.
- **Przekaż do księgowości:** after the four-eyes approval, one email to the accounting office (`crm.kontrahent`, typ `księgowość`: Biuro Rachunkowe Saldo Sp. z o.o.) through the normal send path, with the rozdzielnik XLSX from the app's export and the project's KSeF invoice files. The message, the XLSX and an event (recipient, files, channel) stay on step 6.1, which shows “Przekazano do księgowości”; step 6.3 (kto: księgowość) shows the same box.
- **KSeF:** parse a synthetic invoice XML shaped like the FA schema (P_1 date, P_2 number, seller NIP, FaWiersz lines, P_15 gross). Match it to the contract by NIP and amount, within ±1%.
- **Cost (2.1):** the sum over lokale of m² × the chosen offer’s price per m², plus the other positions. Computed per lokal and in total in `Decimal`, rounded half-up to grosze at the end.
- **Rozdzielnik (6.2):** per lokal, the slab cost from shared invoices (gross) × the lokal’s accepted m² / the sum of accepted m² × the owners’ share. Round half-up to grosze. The difference to the target goes to `roznica_fundusz` (D9) and shows on the sheet.

Cost, the rozdzielnik, the Kanban rule and four eyes all get unit tests.

## 11. Data

**Reuse:** `crm.*` (read only, except contacts), and from `app`: `projekt`, `projekt_lokal`, `pozycja`, `oferta`, `oferta_pozycja`, `umowa`, `podpis`, `faktura`, `rozdzielnik`, `rozdzielnik_pozycja`, `wiadomosc`, `notatka`, `plik`, `zdarzenie`, `ustawienia`, `uzytkownik`; and `audit.*`.

**Add,** in the schema files that the demo reset runs, so a reset rebuilds them:

- `app.krok_projektu`: id, projekt_id, etap_nr, etap_nazwa, nr, nazwa, opis, wskazowki (jsonb), typ, akcja_ai, tor, kto, kolejnosc, opcjonalny, status, wlasciciel_id (→ app.uzytkownik), termin, rozpoczeto, zakonczono, komentarz, usunieto.
- `app.projekt`: wlasciciel_id, preset, udzial_wlascicieli_proc.
- `app.projekt_lokal`: m2_umowa, m2_umowa_zrodlo, gotowosc_kanal, gotowosc_data.
- `app.faktura`: dzielona_z_wlascicielami (boolean).
- `app.email_przychodzacy`: id, message_id, od, do, temat, tresc, otrzymano, pliki (ids), projekt_id, krok_id, klasyfikacja (jsonb), status (nowy, przypisany, zignorowany).
- `app.ai_cache`: klucz, akcja, wynik (jsonb), model, utworzono.
- `app.wiadomosc`: allow mode `smtp`.

`app.projekt_stan` and the event-derived engine no longer decide step status. Keep the tables, stop writing them, and base the Kanban on `app.krok_projektu`.

Every write keeps the audit pattern (`app.actor`, `app.reason`) and pairs with an `app.zdarzenie` row. Never DELETE; soft-delete instead.

## 12. Demo data

Seeded after every reset:

- Users admin, Bolek and Lolek; the accounting office in the register of companies.
- The seven projects of `docs/DEMO_CASES.md` (built by `db/demo_projects.py`) on the demo clock 2027-05-17: L16 in Nie rozpoczęte; G27, J8 and UCH in W toku; L14 (no event for 6 days) and S5 (blocked by hand, with a reason) in Zablokowane; S3 in Zakończone.
- **The demo project L14:** “Remont balkonów – WM Lipowa 14, piony 3–5”, from Remont z inspektorem, at stage 1 with 1.1 and the inspector track (1.5, 1.6) done.
- **The stage-4 project J8:** readiness answers for 15 lokale (9 gotowy, 3 without an answer, 2 przeszkoda, 1 odmowa); contract signed by email.
- **The stage-6 project G27:** accepted m² and a shared invoice, step 6.1 ready for the rozdzielnik beat; contracts signed in person.
- **UCH:** an Uchwała właścicieli project on all 64 lokale of Jaśminowa 8, with 39 votes in (49,24 % za).
- Every done or in-progress step has its fields, files, comments and dates; the history events carry the story’s dates.
- Demo parties’ emails as plus-addresses (section 9).

`demo/make_documents.py` makes the synthetic documents, all marked “Dane syntetyczne”, and lists each case’s files in `demo/dokumenty/manifest.json` (case, step, who added it and when):

- Contractor and inspector offers as PDF. In the L14 contractor offers, one pion’s m² differ from the register.
- KSeF-shaped XML invoices.
- Board resolutions and emails, contract drafts and signed copies, protocols, notices, the resolution draft and the scanned paper vote cards.

## 13. Acceptance checks

1. Each user logs in with `123`; a wrong password is refused.
2. The top bar shows the five tabs and the user’s name.
3. A project created from each template gets the template’s stages and steps, and every step’s owner is the project’s owner.
4. Changing the project’s owner asks about N steps. With Tak, it changes only the steps that had the old owner.
5. A project with no started step sits in Nie rozpoczęte. After one comment it moves to W toku. After N+1 demo days with no event it moves to Zablokowane. With every step done or skipped, it moves to Zakończone.
6. In the project view, only the selected stage shows its steps, and the status dots use the palette.
7. Zakończ with a comment logs an event carrying the comment; Cofnij reopens the step.
8. A step on the inspector track can be finished while the contractor track is still open.
9. An optional step can be skipped only with a reason; a required one cannot be skipped.
10. Adding a step and deleting a not-started step are both logged; a started step cannot be deleted.
11. A PDF uploaded to a step downloads as the same file.
12. In Dane, searching a seeded surname returns owners with phone, email and bank account, and opening a card logs `dane_podglad`.
13. zapytanie_ofertowe shows a draft, and Wyślij sends it to allowlisted plus-addresses. A recipient outside the allowlist is refused.
14. After `demo/inject_offers.py`, “Sprawdź skrzynkę” imports 3 emails. Triage proposes the demo project and its inquiry step (1.2, the email block that collects offers), and Przypisz stores the offers with their fields.
15. podsumowanie_ofert shows the table computed in code and the AI summary. Prześlij zarządowi sends the prepopulated email.
16. In Ustal zakres i koszt (the lokale list with register m² and cost), picking piony fills lokale and m² from the register, and the off-register pion is flagged.
17. The rozdzielnik’s amounts sum to the target plus the rounding difference shown. Bolek computes it, Bolek’s approval is refused, Lolek approves, and the XLSX downloads.
18. With `cache_only` and no API key, every AI action in the demo script still works.
19. Resetuj demo restores the seeded state.
20. All UI text is Polish, with no helper subtitles where labels suffice.

## 14. Demo script (10 minutes)

One happy path, Bolek's working day. Before the call: Resetuj demo (it leaves Tryb AI on Tylko pamięć and Poczta on Skrzynka demo, so nothing depends on the API or Gmail), log in as Bolek, and log in as Lolek in a second (InPrivate) window. No field needs typing.

| # | Time | Beat |
| --- | --- | --- |
| 1 | 0:45 | Start as Bolek: Moje zadania (L14 1.2 Po terminie), Do zatwierdzenia, Ostatnie zmiany. Click 1.2 Zbierz oferty – wykonawca. |
| 2 | 1:15 | L14 1.2: Przygotuj szkic (AI drafts the inquiry from the register for five companies); Wyślij. |
| 3 | 1:00 | Sprawdź skrzynkę: three offers; Analizuj; Przypisz three times: the comparison, pion 4 flagged, Fasadex cheapest. |
| 4 | 0:45 | Step 1.3: Przygotuj szkic (the AI summary with the table); Wyślij to the board. Step 1.4: Fasadex, Zapisz. |
| 5 | 0:20 | Projekty: L14 has moved from Zablokowane to W toku. Click Grabowa 27: step 6.1 opens with two KSeF invoices matched to the contracts, owners' share 50 %. |
| 6 | 0:40 | Oblicz: the rozdzielnik per lokal to the grosz; Wyjątki shows lokal 8 accepted at 4,70 m² against 5,10 m² in the contract. Zatwierdź as Bolek: refused (four eyes). |
| 7 | 1:00 | Lolek's window, F5: Do zatwierdzenia shows the rozdzielnik Bolek computed; click it; Zatwierdź; Przekaż do księgowości: the XLSX and both invoices go to the accounting office; the box and Historia show who, when, what and how. |
| 8 | 0:45 | Dane: type Fasadex, the phone number. |
| 9 | 1:30 | Other processes: the Uchwała project UCH 3.1 runs on the same step card (votes per lokal, 49,24 % za); Opcje → Presety lists the three templates. |

Total 8:00. `python -m demo.rehearse` runs these beats (and the older ones) through the app's routes and checks each one, all AI answers from the cache and every send in the simulated mailbox.

## 15. Out of v0

Drag-and-drop on the board; a template editor (presets are files); hard step dependencies; the Gmail API with OAuth; background mail polling; autonomous agents; AI-written contract clauses; roles beyond four eyes; the KSeF API; posting to accounting; e-signature; a resident portal, reply links or WhatsApp; mobile layout; notifications outside the Start page.
