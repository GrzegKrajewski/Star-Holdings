# Nava case · Tool building principles v0.2

Dec 21, 2026 · @Grzegorz Krajewski

## What we are building

We are building a renovation-project module for Nava’s platform: the one place where a works project in a wspólnota runs, from the zarząd’s decision to the rozdzielnik. It is greenfield and the system of record for these projects (D4), with a Polish UI (D2) and synthetic demo data (D5).

It has to show four things, on screen, in about 10 minutes of demo:

- **Clarity and audit:** where each project, step, lokal and document stands, and who changed what.
- **Less manual work:** code computes areas, costs and the rozdzielnik; AI reads documents and drafts messages; a person approves.
- **Small change at the edges:** outside parties keep email, paper signatures, KSeF and a file for accounting.
- **Faster onboarding:** the template walks a new administrator through every step.

How this doc is used: every development instruction names the principles it applies (P1–P12). Breaking a principle needs a decision logged in case\_memory.md. Facts cite the transcript (N1/N2 + timestamp); everything else is an assumption with an A-id.

## Principles

Twelve rules, in priority order. When two clash, the lower number wins.

1. **P1 · Trace it or cut it.** A feature ships only if it removes a bottleneck in the as-is map and moves a task-3 metric. Every instruction names both; anything else goes on the Later list.
2. **P2 · Thin everywhere, deep in one place.** Across the whole process the tool is thin: steps, owner, status, documents, log. It goes deep in one slice: per-lokal data from scope to rozdzielnik.
   - The same lokal × m² data appears in the contract (N2 00:46–01:38), the stack protocols (N2 07:04) and the rozdzielnik (N2 09:09–10:00), each put together separately, with area discrepancies on the way (N2 01:39).
   - The thin frame alone is a project tracker any tool could be. The depth is why this one exists.
3. **P3 · Change the centre, keep the edges.** The module is the system of record (D4). Outside parties see nothing new in v0: zarząd, wykonawca and inspektor get email, signatures stay on paper, invoices come from KSeF, accounting gets a file.
4. **P4 · Fixed phases, configurable steps.** Step types are code, templates are data, projects are instances (see Customization model).
5. **P5 · Wspólnota rules are parameters.** Anything that differs between wspólnoty sits on the wspólnota or project with its source document, never in code. Examples: the resident share of slab cost, 50% by uchwała here and not everywhere (N2 09:09–10:00); two of four zarząd members sign (N2 02:52).
6. **P6 · The step is the handbook.** Each template step carries its goal, how to do it in three lines, required documents, definition of done, and known pitfalls (e.g. balconies not cleared, N2 05:18–06:20). “Co dalej” is computed from the template, without AI.
7. **P7 · Code for numbers, LLM for language.** Areas, costs and the rozdzielnik are deterministic: money in integer grosze, the rounding remainder allocated so the split sums exactly to the invoice, a few unit tests. KSeF invoices are structured XML, so parse them, don’t prompt. The LLM only reads documents and writes text.
8. **P8 · Two AI capabilities, named honestly.**
   - **Czytaj** turns a document (signed protocol scan, offer, contract) into structured fields and flags where it disagrees with the project, e.g. an area discrepancy.
   - **Pisz** drafts text from project state: resident notice, email to zarząd or wykonawca, reminder, status summary.
   - Both return JSON against a schema, show their source, and wait for accept, edit or reject. The v0 “agent” is a blocker panel: deterministic checks (overdue step, missing signature, lokal not ready), each with a one-click Pisz draft. It is not called autonomous, because it isn’t.
9. **P9 · A named person approves money, legal and anything sent out.** Nothing is sent, charged or marked signed without a user’s click. The rozdzielnik gets a four-eyes check before export: whoever prepares it can’t approve it, enforced in code. Today the preparer sends it to accounting and asks a colleague, here the team head, to validate it first (N2 10:02–10:23). Legal escalation is tracked, not drafted.
10. **P10 · Every number and change has a source.** Each lokal value shows where it came from: CRM import, a protocol, or a manual edit by whom. Every action writes one event (who, what, when, human or AI). That log is the audit trail, the status view, and the data for task 3 and the adoption dashboard.
11. **P11 · Off the shelf, one readable repo.** Managed services with SDKs, no custom connectors; anything bespoke goes on the engineering list. The README keeps two lists from day one, Built and Engineering next, and prompts live versioned in one folder.
12. **P12 · Build to the demo script.** Write the 10-minute script first: at most five beats, each one bottleneck shown before and after, numbers labelled as estimates. Build in that order and stop at the cut line. On screen: “Dane syntetyczne” (D5), invented names only (NDA), a reset button, cached AI outputs, and a Loom as backup.

## Customization model

Phases are fixed for every works project, so cycle time compares across project types and companies. Steps vary by template, so Spółka B fits without new code.

1. **Step types (code).** A library of at most eight: zadanie, decyzja zarządu, oferty, dokument do podpisu, komunikat, zakres lokali, faktura, rozdzielnik. Anything else is a zadanie with a checklist.
2. **Templates (data).** An ordered list of steps under the fixed phases, each with its guidance (P6) and default parameters (P5). Balcony renovation is one template; a roof or façade renovation is another seed file.
3. **Projects (instances).** The administrator can skip a step with a reason or add an ad-hoc step. Both are logged, and repeated skips or additions show where a template needs changing.

Proposed phases, taken from the order of the transcript: Inicjacja · Wykonawca i oferty · Umowy · Przygotowanie · Realizacja · Odbiór · Rozliczenie.

The boundary between me and engineering: a new template or parameter is configuration I do; a new step type is engineering. There is no template editor in v0; templates are seed files.

Exceptions stay simple. A lokal can move to przeszkoda or odmowa (N2 05:53–08:34), which carries a note, documents and manual steps (wezwanie, kancelaria, separate protocol). A legal-escalation sub-template is Later.

A free-form process builder was rejected. It gives flexibility but no comparable metrics and no onboarding path: each administrator would rebuild the process their own way, which is the problem we are solving.

## Data model v0

Twelve entities, Polish names in code and UI. Master data comes from the CRM (A4); everything else is created in the tool.

| Entity | Holds | Source |
| --- | --- | --- |
| Wspólnota | Name, buildings, signing rule, parameters | CRM (A4) |
| Pion | Stack within a building | CRM (A4) |
| Lokal | Number, pion, owner contact, udział, balcony m² with its source | CRM; m² added once per building (A4) |
| Strona | Zarząd member, wykonawca, inspektor, kancelaria: role, contact | CRM or entered |
| Szablon, KrokSzablonu | Phase, step type, order, guidance, default parameters | Seed file |
| Projekt | Wspólnota, template, parameters (e.g. resident share + uchwała), status | Tool |
| Krok | Step instance: status, owner, due date, done date, skip reason | Tool |
| LokalProjektu | Lokal in scope: readiness, m² planned vs accepted, obstacle note | Tool + Czytaj |
| Dokument | Type, file, version, signature status per strona | Upload |
| Faktura | KSeF-shaped invoice: seller, lines, net, gross | File import |
| Rozdzielnik | Amount per lokal, prepared by, approved by, exported at | Computed |
| Zdarzenie | Who, what, when, human or AI, before and after; AI accept, edit or reject | Every action |

Lokal readiness runs w zakresie → powiadomiony → gotowy → wykonany → odebrany, with przeszkoda and odmowa as side states. The tool records the outcome whatever channel it came through (A5).

## Stack and integrations

The tools are not chosen yet. Each part is defined by its purpose and its goal in v0; tools are picked during design against the criteria at the end of this section.

| Part | Purpose | Goal in v0 |
| --- | --- | --- |
| Web app | The screens the administrator works in: projects, steps, lokale, documents | Runs in a browser with a Polish UI, hosted or local |
| Database and file storage | System of record: master data, projects, documents, event log | Every number and change kept with its source (P10) |
| LLM service | Czytaj and Pisz: read documents, draft text | Structured output; reads PDFs and scans, writes Polish; the model is set in one place (P7, P8) |
| Email sending | Sends what a user approved, logged on the project | Outside parties keep their channel (P3) |
| Hosting | A link the founders can open, behind a password | The same app also runs locally for the live demo (P12) |

*Diagram: One system of record in the middle; the edges keep their channels (v0 architecture · files in, email and XLSX out)*

Only the middle is new. Everything coming in is a file or an upload, not a custom connector (P11), and everything going out passes the approval gate (P9).

How each edge connects in v0, and what engineering would build next:

| Edge | v0 | Engineering next |
| --- | --- | --- |
| CRM | CSV import, validated (missing m², lokal without pion) | Live sync |
| Email out | Sent from the app to demo inboxes, logged on the project | Company domain, threads |
| Email in | Email or PDF uploaded into the project; Czytaj files it | Mailbox connection |
| Documents | The project holds the one current copy of every document; emails and the Weston task carry sent copies or links, never the record | Move open Weston tasks in; one document store across the platform |
| Signatures | Paper; status per strona; the scan closes it | E-signature |
| KSeF | Import a KSeF-shaped invoice file | Direct KSeF connection |
| Accounting | Rozdzielnik exported as XLSX | Posting integration |
| Resident notices | Pisz drafts one notice; once approved it goes out by email, as a PDF to post in the stairwells, and as a notification in the resident app (posted by hand in v0) | Notification sent from the module through the app, with delivery per lokal |
| Residents | Outcome per lokal, any channel (A5) | Unified inbox incl. WhatsApp |
| Users | No login; a user switcher records who acted, and the approver can’t be the preparer (P9) | Login and roles |

Any tool picked for a part has to meet five criteria:

- A managed service with a documented SDK or API, so no custom connector (P11).
- A free or trial tier that covers the POC.
- Runs the same way hosted and locally.
- Something engineering would recognise and could take over.
- Fast to set up: from zero to a hosted link in under an hour, so the build fits the case’s 6–8 hours.

Before any real data goes in, hosting and processing also need a GDPR check.
