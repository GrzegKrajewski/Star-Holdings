# Renovation module: functional document v0

Dec 21, 2026 · @Grzegorz Krajewski

*Markdown copy of the Claude Doc of the same name, 21 Dec 2026; the live version is the doc. It supports the to-be process map (Balcony_Renovation_ToBe_Process_Map.md, long and short), which is the process reference.*

## Summary

The renovation module runs a wspólnota’s works project from the zarząd’s approval to the owners’ charges, on the existing Vava State Remonty database. This document fixes what the tool must do in v0. Screens and look are specified separately.

- **Process:** 19 steps in six stages. Balcony renovation is the first template; stairwell painting, already in the database, is the reuse test.
- **Improvements:** base, the project is the record; A, one register for scope and cost; B, readiness per lokal from a notice 2–4 weeks before the start; C, invoice to rozdzielnik in code with a four-eyes approval.
- **Automated:** 2.1 (scope and cost) and 6.2 (rozdzielnik), each confirmed by a person. AI reads offers and drafts messages. Nothing is sent, charged or signed without a click (P9).
- **Stays as today:** the zarząd, contractor and inspector keep email and paper; KSeF stays the invoice source; accounting gets a file (P3). The contractor’s own pre-start check is not tracked.
- **Stress test:** of 15 scenarios, 7 work as designed and 8 need a rule, a field or a decision before build.
- **To build:** 27 capabilities on the existing schema, four schema additions, one engine rule, four changes to the balcony template, and synthetic documents for one demo project.

*Draft (AI) for validation. Supports the to-be process map (long and short versions), which is the process reference. Facts cite the transcript (N1/N2 + timestamp); schema facts come from the database export of 21 Dec 2026; times are estimates (map A-10, A-11; A12).*

## To-be process

Each to-be step maps to one or more steps of the balcony template, `proces/remont_balkonow.yaml`, by their stable ids. Green steps are automated; the amber outline marks the four-eyes approval.

![To-be process: five lanes, six stages; automated steps in green, the four-eyes approval in amber, the as-is step in grey under each box](Balcony_Renovation_ToBe_Process_Diagram.png)

| Step | Performer | What the tool does | Person decides | Template step (id) |
| --- | --- | --- | --- | --- |
| 1.1 Approve and open the project | Zarząd; administrator | Records the zarząd’s consent with its email. Opens the project from the template with its parameters: uchwała, owners’ share, signing rule from the CRM. | Zarząd consents | 1.1 Zatwierdź remont; 1.2 Utwórz projekt z rejestru |
| 1.2 Collect offers | Administrator | Inquiries go out by email as today; each offer is uploaded to the project. | – | 1.3, 1.4; inspector 7.1, 7.2 |
| 1.3 Choose the offer | Zarząd | Records the choice per party with the zarząd’s email. | Zarząd chooses | 1.5; inspector 7.3 |
| 2.1 Define scope and cost (automated) | Administrator; system | Lokale and m² of the chosen piony come from the register. Czytaj reads the chosen offer’s prices. Code computes cost per lokal and compares m² per pion. | Administrator confirms each figure | 2.1 Przygotuj aneks |
| 2.2 Settle discrepancies, if figures differ | Administrator (+ zarząd) | Pisz drafts the email with the discrepancy table. Settled figures are recorded with their source and locked. | Administrator sends; zarząd settles | 2.1 Przygotuj aneks |
| 2.3 Prepare the contract | Administrator | Generates Załącznik nr 1 and the key terms; the body comes from the standard contract. Pisz drafts the cover note. | Administrator approves | 2.1 Przygotuj aneks |
| 2.4 Revise the draft with the zarząd | Administrator (+ zarząd) | Keeps each version on the project. | – | 2.2 Uzgodnij umowę z zarządem |
| 3.1 Sign and file the contract | Administrator | Tracks signatures per strona against the signing rule. The uploaded scan closes the step. | – | 3.1 Zbierz podpisy; 3.2 Dołącz podpisane umowy |
| 4.1 Notify residents 2–4 weeks before the start | Administrator | Once the start date is agreed, Pisz drafts one notice: email, printable PDF, app text, and a call script for owners without email. At T-7 it drafts a reminder for lokale without an answer. | Administrator approves each message | 4.1 Zawiadom właścicieli |
| 4.2 Clear the balcony; confirming is optional | Residents; administrator records | Records answers from any channel per lokal. No answer means not checked, not blocked. | – | 4.2 Przygotowanie balkonów |
| 4.3 Chase lokale with obstacles, if any | Administrator | Lists lokale in przeszkoda or odmowa from the first notice to the start. An odmowa opens the X-01 sub-steps. | Legal steps stay with people | 4.4 Usuń przeszkody z właścicielami |
| 4.4 Open the works with a protocol | Administrator (+ contractor, inspector) | The uploaded protocol scan closes the step. | – | 4.5 Przekaż plac budowy |
| 5.1 Carry out the works | Contractor (+ inspector) | An obstacle found on site sets the lokal to przeszkoda. | – | 5.1 Remont |
| 5.2 Accept the works | Administrator (+ contractor, inspector) | Accepted m² per lokal are entered per pion, prefilled with the contracted m²; each change keeps its source. | Administrator confirms | 5.2 Odbierz roboty (obmiar per pion) |
| 6.1 Import and match the invoice | Administrator | Parses the KSeF XML, matches it to the contract by NIP and amount, and flags a mismatch. Pisz drafts the note to the zarząd. | Administrator approves the note | 6.1 Zarejestruj i sprawdź faktury |
| 6.2 Compute the rozdzielnik (automated), if owners pay | System; preparer | Code computes each lokal’s charge; the preparer reviews and submits it. | Preparer submits | 6.2 Oblicz rozdzielnik |
| 6.3 Approve the rozdzielnik, if owners pay | A second administrator | Shows only the exceptions and blocks self-approval. Approval unlocks the XLSX. | Approver approves | 6.3 Zatwierdź rozdzielnik |
| 6.4 Charge the owners’ share, if owners pay | Administrator, then accounting | The administrator hands the approved XLSX to accounting, which charges outside the tool. | – | 6.4 Przekaż obciążenia do księgowości |
| 6.5 Pay the invoice | Accounting | Records the payment. | – | 6.5 Zapłać faktury |

Template step 4.3, Sprawdź balkony przed startem, has no to-be step. It is the contractor’s own activity and leaves the template.

## Stress test

The as-is map holds as a description of one instance. Its weak points are the times and the unobserved tail, and none of them changes the design. The to-be handles 7 of 15 scenarios as designed; 8 need a rule, a field or a decision before build.

### As-is map

| Check | Finding | Effect on the design | How to verify |
| --- | --- | --- | --- |
| One instance | Narrated from memory while driving, still open at recording (N2 09:09); 6.3–6.5 were not observed | The settlement steps are the least certain part | Walk-through; accounting |
| Work times | Every time is an AI estimate (map A-10, A-11) | They carry the savings figures, not the design | One-week time diary in the pilot |
| Largest blocks | 2.4 revisions (3–12 h) and 5.3 protocols (4–10 h) are about a third of the as-is total | They are most of what the to-be leaves, so verify them first | Email history; protocol dates |
| Parallel contracting | Not stated; narration order is not sequence (map A-03) | Decides whether the engine needs parallel steps (D10) | Dates of the inspector offer and contract |
| Volume | 20–70 h × 15–20 projects = 300–1,400 h a year per 100 buildings, about 7–30 h a week | Reaches “dozens of hours a week” only at the top; the rest must come from other renovation types (A8) | Spółka A’s project list |
| Weston entries “overwritten” (N2 04:24) | Ambiguous | None: the project replaces the Weston task | Walk-through |

### To-be scenarios

| Scenario | Result | How the to-be handles it | Gap and action |
| --- | --- | --- | --- |
| 1. Every owner confirms before T-7 | Handled | All lokale are gotowy; the works open on time; nobody is chased. | – |
| 2. An owner doesn’t answer and the balcony is clear | Handled | The lokal stays nie sprawdzono; the works go ahead; nobody is chased. | – |
| 3. An owner doesn’t answer and the balcony is blocked on the start day | Handled | The contractor reports it; the lokal goes to przeszkoda and is chased during the works, as today. | LOSS is reduced, not resolved. Track lokale confirmed before the start and obstacles found on site (task 3). |
| 4. An owner refuses (X-01) | Handled | Odmowa with its sub-steps and files; a separate contract, protocol and invoice for that lokal. | Include it in the mock data. |
| 5. The offer’s m² differ from the register | Gap | 2.2 settles them with the zarząd. | No field holds a settled m² per lokal: projekt_lokal has m2_ewidencja and m2_obmiar only. Add m2_umowa with its source (F-13). |
| 6. Accepted m² differ from contracted | Handled | m2_obmiar per lokal; the difference shows in the 6.3 exceptions. | – |
| 7. A correction invoice (KOR) arrives after the rozdzielnik went to accounting | Gap | app.faktura links the KOR through korygowana_id. | No korekta flow for the rozdzielnik. In v0, lock it after export and flag the KOR; a korekta is Later (F-34). |
| 8. Several invoices per project | Gap | Each is matched to its contract. | Nothing marks which invoices or lines the owners share. Add a flag on app.faktura (F-31). |
| 9. The split leaves grosze | Gap | The database sends the difference to the repair fund (roznica_fundusz); principle P7 spreads it over the lokale. | Decide D9. |
| 10. The owners’ share is not 50%, or zero | Gap | The share is a project parameter with its uchwała; 0% skips 6.2–6.4. | app.projekt has the uchwała number and date but no share. Add the field (F-01). |
| 11. The preparer tries to approve, or the approver is away | Gap | Self-approval is blocked; any other administrator can approve; flagged after 2 days. | uzytkownik.rola holds one role. Rule: an administrator or zatwierdzający approves, never the one in obliczyl (F-33). |
| 12. An owner has no email | Handled | v_kontakt gives the phone channel; a printed notice and a call script (wiadomosc kanal telefon, druk). | – |
| 13. The start date moves after the notice | Gap | Not covered by the current template. | Draft a change-of-date notice and re-base the reminder; flag a start_plan change after a notice (F-25). |
| 14. Contractor and inspector contracted in parallel | Gap | Both offer rounds run at once in practice. | The engine keeps one current step (projekt_stan.krok), and the inspector steps sit after the contractor’s. Decide D10. |
| 15. A second project type | Handled | malowanie_klatek runs on the same engine, without a rozdzielnik. | – |

Also handled as designed: a zarząd member away (signing rule in the CRM), a lokal sold mid-project (charges are per lokal; the owner is read at export), no inspector needed (optional steps), and missing CRM data (2.1 blocks until it is entered with a source).

### Numbers

Balconies alone save about 2–11 h a week per 100 buildings. Company work goes from about 20–70 h to 15–44 h per project, 5–26 h less; at 15–20 projects that is 75–520 h a year.

Cycle time barely moves. The gain is the tail: acceptance to owners charged goes from open-ended to under a week (A17).

The case for the module therefore rests on three things the pilot measures: the same template across renovation types (A8), wrong charges avoided, and the tail.

## Capabilities

The tool needs 27 capabilities in v0, grouped by improvement. Each names the to-be steps it serves and the tables it uses; “new” marks a schema addition (see Configuration and schema changes).

### Base: the project is the record

| ID | Capability | Steps | Data |
| --- | --- | --- | --- |
| F-01 | Open a project from a template for a wspólnota and building, with its parameters: uchwała number and date, owners’ share %, budget. | 1.1 | app.projekt (share: new) |
| F-02 | Show each live project’s current step, who it waits on, days waiting and an inactivity flag, on the demo clock. | All | app.v_projekt_status |
| F-03 | Mark a step done, skip it with a reason, or undo it. A parallel party’s steps can be completed out of order (D10). | All | app.zdarzenie; engine |
| F-04 | Attach files and notes to the project or a step; delete softly only. | All | app.plik, app.notatka |
| F-05 | Log every action as an event (who, what, when, human or AI, before and after) and keep the audit trail. | All | app.zdarzenie, audit.zmiana |
| F-06 | Messages: draft, approve, pass to Gmail, print, or use as a call script; record the outcome. Recipients come from the CRM only. | 2.2, 2.3, 4.1, 6.1 | app.wiadomosc |
| F-07 | Users with roles (administrator, zatwierdzający, księgowość) and a user switcher for the demo. | All | app.uzytkownik |

### A: one register for scope and cost

| ID | Capability | Steps | Data |
| --- | --- | --- | --- |
| F-10 | Pick piony; copy their lokale and balcony m² from the register with the source. Block the step while a lokal lacks m² or a pion. | 2.1 | app.projekt_lokal, app.pozycja, crm.v_lokal |
| F-11 | Upload offers. Czytaj reads the chosen offer’s unit prices and quantities into fields; the administrator accepts, edits or rejects each. | 1.2, 2.1 | app.oferta, app.oferta_pozycja, app.plik |
| F-12 | Compute cost per lokal and in total in code, in decimals and grosze. Compare the offer’s m² per pion with the register and list the differences. | 2.1 | app.pozycja, app.projekt_lokal |
| F-13 | Pisz drafts the discrepancy email to the zarząd. The settled m² per lokal are recorded with their source and locked. | 2.2 | app.wiadomosc; projekt_lokal.m2_umowa (new) |
| F-14 | Generate Załącznik nr 1 (lokale and m² per pion, prices, cost per pion and total) and the key terms as PDF; Pisz drafts the cover note. | 2.3 | app.umowa, app.plik |
| F-15 | Track signatures per strona against the wspólnota’s signing rule; the uploaded scan closes the step. | 3.1 | app.podpis, crm.v_zarzad |

### B: readiness per lokal before the works

| ID | Capability | Steps | Data |
| --- | --- | --- | --- |
| F-20 | Once the start date is agreed, Pisz drafts the notice from project data: email, printable PDF, app text, call script for owners without email. The first notice goes 2–4 weeks before the start. | 4.1 | app.wiadomosc, crm.v_kontakt |
| F-21 | At T-7, draft a reminder for lokale without an answer; the administrator sends each. | 4.1 | app.wiadomosc |
| F-22 | Record readiness per lokal (nie sprawdzono, gotowy, przeszkoda, odmowa, nie dotyczy) with a note, the channel and the date. | 4.2 | projekt_lokal.gotowosc (channel, date: new) |
| F-23 | List lokale in przeszkoda or odmowa from the first notice to the start, as the chase list. | 4.3 | app.v_lokal_projektu |
| F-24 | An odmowa opens a checklist of manual sub-steps (wezwanie, kancelaria, upoważnienie, separate protocol), each with its files. | 4.3 | app.notatka, app.plik |
| F-25 | When start_plan changes after a notice, flag it, draft a change-of-date notice and re-base the reminder. | 4.1 | app.projekt, app.wiadomosc |

### C: invoice to rozdzielnik in code

| ID | Capability | Steps | Data |
| --- | --- | --- | --- |
| F-30 | Enter accepted m² per lokal per pion, prefilled with the contracted m²; each change keeps its source. | 5.2 | projekt_lokal.m2_obmiar |
| F-31 | Import a KSeF XML invoice (VAT or KOR), match it to the contract by NIP and amount, flag mismatches, and mark which invoices or lines the owners share. | 6.1 | app.faktura (shared flag: new) |
| F-32 | Compute the rozdzielnik in code: shared slab cost × each lokal’s share of accepted m² × the owners’ %, in grosze, with the rounding rule of D9. | 6.2 | app.rozdzielnik, app.rozdzielnik_pozycja |
| F-33 | Four eyes: the preparer submits; another administrator or zatwierdzający approves; self-approval is blocked; the approver sees only exceptions; flag after 2 days. | 6.3 | app.rozdzielnik |
| F-34 | Export the approved rozdzielnik as XLSX for accounting and log the handover. Lock it after export and flag any later KOR. | 6.4 | app.rozdzielnik |
| F-35 | Pisz drafts the note to the zarząd about a received invoice. | 6.1 | app.wiadomosc |

### AI and demo

| ID | Capability | Steps | Data |
| --- | --- | --- | --- |
| F-40 | Every AI output (Czytaj fields, Pisz drafts) shows its source and waits for accept, edit or reject. The outcome is logged, which gives the edit rate for task 3. | 2.1, 2.2, 2.3, 4.1, 6.1 | app.zdarzenie |
| F-41 | Demo mode: cached AI outputs, the demo clock, a reset, and the “Dane syntetyczne” label on screen. | All | app.ustawienia |

## Templates

Two process templates exist, and the balcony one needs four changes. Four documents come from code, seven messages from Pisz and one reader from Czytaj, plus one reader for bonus D. Structures are assumed because no samples exist (Q2); content is synthetic (D5).

| Template | Type | Status | Step | Holds |
| --- | --- | --- | --- | --- |
| remont_balkonow.yaml | Process | Change | All | Remove 4.3 Sprawdź balkony przed startem. 4.1: first notice 2–4 weeks before the start, reminder at T-7 (now T-14 and T-7). Inspector steps 7.1–7.3 completable out of order (D10). Guidance per step: goal, how in three lines, required documents, definition of done, pitfalls (P6). |
| malowanie_klatek.yaml | Process | Exists | All | 14 steps, no rozdzielnik; the reuse test. |
| Załącznik nr 1 do umowy (PDF) | Document | New | 2.3 | Lokale and m² per pion, unit prices, cost per pion and in total |
| Kluczowe warunki umowy | Document | New | 2.3 | Parties, amounts, start date, deadline, warranty, who signs |
| Protokół odbioru: pola | Document | New | 5.2 | Pion, lokal, contracted m², accepted m², remark, source |
| Rozdzielnik dla księgowości (XLSX) | Document | New | 6.4 | Lokal, owner, accepted m², share, amount in PLN, total, rounding difference, prepared by, approved by, date |
| Pismo przewodnie do zarządu | Message | New | 2.3 | The draft attached, what it contains, what to check |
| E-mail do zarządu: rozbieżności metrażu | Message | New | 2.2 | The piony that differ, offer vs register m², the proposed figure, the question to answer |
| Ogłoszenie dla mieszkańców | Message | New | 4.1 | Dates, piony and lokale, what to remove, how to confirm (optional), contact; as email, stairwell PDF and app text |
| Przypomnienie (T-7) | Message | New | 4.1 | For lokale without an answer: dates, what to remove, contact |
| Zmiana terminu | Message | New | 4.1 | Old and new dates, what stays the same |
| Skrypt rozmowy | Message | New | 4.1, 4.3 | For owners without email or with an obstacle: what to say, what to record |
| Notatka do zarządu o fakturze | Message | New | 6.1 | The invoice, its amount, the match to the contract |
| Czytaj: oferta | Reader | New | 2.1 | JSON schema: seller and NIP, date, validity, lines (item, unit, quantity per pion, net unit price, VAT), totals, deadline, warranty; the page each value came from |
| Czytaj: protokół | Reader | Bonus D | 5.2 | Accepted m² per lokal and which signatures are present |

Every Pisz prompt follows the same rules: Polish, plain and formal; names, dates and numbers only from project data; no legal wording; output as JSON with subject and body. Prompts are versioned in one folder, `prompts/` (P11).

## Connections and tools

One database sits in the middle, and every edge in v0 is a file, an upload or a handoff. Nothing outside the app writes projects (P3, P11).

| Part | v0 | Engineering next |
| --- | --- | --- |
| Database | Supabase Postgres with schemas crm, app and audit, already seeded. Other systems connect through the session pooler with their own role in integracja_ro or integracja_rw. | A separate Supabase project for anything beyond the demo |
| Process engine | Python; reads `proces/*.yaml` and derives each project’s current step from its events into app.projekt_stan | Several open steps at once; a trigger that marks the cache stale after external writes |
| LLM | Claude through the Anthropic API, for Czytaj and Pisz. One model and the API key in configuration, never in code; prompts in `prompts/`. | Evaluations per prompt; confidence thresholds |
| CRM | The crm schema: wspólnoty, buildings, klatki, lokale with balcony m² and udział, owners, zarząd, contractors and inspectors | Live sync with the company CRM |
| Email out | Approved drafts are passed to Gmail. Recipients come only from the CRM and must match the demo allowlist (ALLOWED_EMAIL_PATTERN). | Sending from the company domain, with threads on the project |
| Email in | Emails and PDFs are uploaded to the project. | Mailbox connection; Czytaj files incoming mail |
| KSeF | One KSeF-shaped XML file imported per invoice | Direct KSeF connection |
| Accounting | The approved rozdzielnik as XLSX | Posting integration |
| Documents | PDFs generated by the app; files stored in app.plik, up to 25 MB each | One document store across the platform |
| Signatures | Paper; status per strona; the scan closes the step | E-signature |
| Residents | The notice as email, stairwell PDF and app text, posted by hand; answers recorded per lokal | Push from the module; one inbox for all channels, WhatsApp included |
| Contractor and inspector | Email and paper; no access to the tool | – |

Personal data stays out of LLM calls. Pisz drafts with placeholders, and the app fills in names, addresses and amounts locally. Before any real data goes in, hosting and processing need a GDPR check.

## Mock data

The database already holds a full synthetic CRM and seven projects. What is missing are the documents the tool reads and the answers it records, for one demo project that runs the whole script.

### In the database

Row counts from the export of 21 Dec 2026.

| Data | Rows | Use |
| --- | --- | --- |
| Administrators | 4 | Project owners; a preparer and an approver for the four-eyes test |
| Wspólnoty | 5 | Each with its signing rule |
| Buildings and klatki | 57 and 184 | Scope by building and stairwell |
| Lokale | 3,362 | Pion, floor, udział and balcony m² for the register |
| Owners | 3,237 | Contacts; some have no email |
| Zarząd members | 20 | Signatures and the zarząd’s emails |
| Contractors and inspectors | 8 | Offers, contracts, invoices |
| Projects | 7, with 171 lokale in scope and 62 work positions | The board |
| App users | 3 | Roles |

### To generate

Every item is built from the demo project’s CRM rows, so names, lokale and m² match across documents. All carry “Dane syntetyczne” and invented names only (NDA).

| Item | Count | Content | Scenario |
| --- | --- | --- | --- |
| Demo project | 1 | Balcony renovation of three piony, 15 lokale, contractor and inspector, start date set | All |
| Contractor offers (PDF) | 3 | One is chosen; in it, one pion’s m² differ from the register | 5 |
| Inspector offers (PDF) | 2 | Amounts only | 14 |
| Standard contract body | 1 | The text the key terms and Załącznik nr 1 attach to | – |
| Signed contract scans | 2 | Contractor and inspector, each with two zarząd signatures | – |
| Protocol scans | 5 | Opening, one acceptance per pion, one for X-01’s lokal; one accepted m² differs | 6, bonus D |
| KSeF XML invoices | 4 | Contractor, inspector, X-01’s lokal, and one KOR | 7, 8 |
| Resident answers | 15 lokale | 9 gotowy (6 by email, 2 by phone, 1 by WhatsApp), 3 without an answer, 2 przeszkoda, 1 odmowa | 1–4 |
| Owners without email | 2 of the 15 | Phone channel and call script | 12 |
| App users | 1 more, 4 in all | Two administrators, one zatwierdzający, one księgowość | 11 |
| Board coverage | The 7 existing projects | Check that every board column has a project; add one where it doesn’t | – |
| Second template | 1 project | Stairwell painting in progress | 15 |
| Cached AI outputs | One per AI call in the demo script | Offer read, discrepancy email, notice, reminder, invoice note | F-41 |

## Configuration and schema changes

Rules that differ between wspólnoty or projects are settings, not code (P5). The schema needs four additions and the engine one rule; everything else exists.

### Configuration

| Setting | Where | v0 value |
| --- | --- | --- |
| Owners’ share and its uchwała | Per project | 50%, with the uchwała number and date |
| Signing rule | crm.wspolnota.wymagane_podpisy_zarzadu | 2 |
| Notice cadence | Template step 4.1 | First notice 2–4 weeks before the start; reminder at T-7 |
| Approval rule | App | Approver is an administrator or zatwierdzający, never the preparer; flag after 2 working days |
| Rounding | Rozdzielnik | Per D9 |
| Inactivity flag | app.ustawienia, inactivity_days | As set |
| Demo clock | app.ustawienia, zegar_demo | Set by the demo script |
| Email allowlist | ALLOWED_EMAIL_PATTERN | Demo inboxes only |
| LLM | Configuration | One model; the key in the environment; prompts versioned in `prompts/` |
| AI outputs | Configuration | Cached in the demo, live otherwise |
| Language | UI and messages | Polish (D2) |

### Schema changes

This list comes from the schema export only. Where a field already exists under another name, for example inside app.projekt.zakres, use that instead.

| Change | Where | Why | Capability |
| --- | --- | --- | --- |
| Owners’ share % | app.projekt | The share differs by uchwała, or is zero (scenario 10) | F-01, F-32 |
| Settled m² per lokal, with its source | app.projekt_lokal, m2_umowa | Figures settled with the zarząd need a home (scenario 5) | F-13 |
| Readiness channel and date | app.projekt_lokal | Lokale confirmed before the start is a task 3 metric | F-22 |
| Shared with owners | app.faktura, or per line in linie | Only some invoices and lines feed the rozdzielnik (scenario 8) | F-31 |
| Out-of-order completion of a party’s steps | Engine | Contractor and inspector are contracted in parallel (scenario 14, D10) | F-03 |

Later: a korekta version of the rozdzielnik for correction invoices that arrive after export.

## Decisions and open questions

Five decisions are taken and five wait, each with a recommendation; six facts are left for the walk-through.

**Taken (Grzegorz, 21 Dec 2026)**

- Automated steps sit in the Administrator lane, marked green; there is no System lane.
- A second administrator approves the rozdzielnik; there is no separate approver lane.
- Residents’ confirmation is optional: no answer means not checked, not blocked.
- Notices start 2–4 weeks before the start, once the date is agreed.
- The contractor’s pre-start check is his own activity and not a step in the tool.

**To decide**

| ID | Question | Recommendation |
| --- | --- | --- |
| D8 | Stages: six in the map, seven in the template | Merge the template’s Wybór wykonawcy and Wybór inspektora into one stage, so the map, the diagram and the tool share six stages and cycle time compares per stage. |
| D9 | Rounding: the difference goes to the repair fund (database) or is spread over the lokale (P7) | Keep the database’s roznica_fundusz if accounting agrees: each charge is the exact share rounded, and the difference shows on the rozdzielnik. Update P7. |
| D10 | Parallel contracting: several open steps in the engine, or out-of-order completion | Out-of-order completion: the smaller change. The board keeps showing the earliest open step. |
| D11 | Offers: the template already has inquiry and comparison steps | Keep the steps. v0 uploads offers and reads only the chosen one (F-11); comparison is Later. |
| D12 | Reminders: sent automatically or by click | By click in v0 (P9). This replaces D7. |

**For the walk-through**

- [ ] Does an offer give m² per pion or per lokal (A13)?
- [ ] Does the owners’ 50% cover the slab line only, and gross (A14)?
- [ ] Can accounting charge from the XLSX as specified (A15)?
- [ ] How long do 2.4 revisions and 5.3 protocols really take, as the largest remaining blocks?
- [ ] How many administrators share the projects (A7)?
- [ ] How does the contractor report an obstacle found on the start day: phone, email, message?

**Out of v0:** sending and chasing inquiries; comparing offers; live email in or out; classifying incoming mail; automatic reminders; a reply link for residents; the contract body from a lawyer’s template; e-signature; the KSeF API; posting to accounting; a rozdzielnik korekta; portals for contractors or residents. Screens and look are specified separately.
