# Balcony renovation at Spółka A: to-be process map

Dec 21, 2026 · @Grzegorz Krajewski

*Draft (AI), v1.0. Every time is an estimate until the pilot measures it. This is the full map; the short version stops at the step register. To-be step IDs are new, and each step names the as-is step it comes from. F[N2 04:24] is a transcript fact; A-nn is an as-is map assumption; A12–A17 are to-be assumptions. Capabilities, templates, connections, mock data and configuration are in Renovation_Module_Functional_Document_v0.md.*

## Summary

- **Process:** the as-is scope, from a renovation in the plan gospodarczy to the invoices paid, run as one project in the renovation module, which is its system of record (D4).
- **Shape:** 19 steps in six stages, against 20 in the as-is. Filing joins signing (3.1), chasing owners moves before the works (4.3), and opening the project joins the zarząd’s approval (1.1). Contracting still runs once per party, in parallel.
- **Improvements:** base, the project is the record; A, one register for scope and cost (2.1–2.3); B, readiness per lokal from a notice 2–4 weeks before the start (4.1–4.3); C, invoice to rozdzielnik in code with a four-eyes approval (5.2, 6.1–6.4).
- **Automated:** 2.1 scope and cost, and 6.2 rozdzielnik, each confirmed by a person. AI reads the chosen offer and drafts messages; nothing is sent, charged or signed without a click (P9).
- **Work:** about 20–70 h of company work per project becomes about 15–44 h, 5–26 h less; 75–520 h a year per 100 buildings (A12).
- **Time:** the main path stays at about 2.5–6.5 months. The tail changes: acceptance to owners charged was open at recording and targets under a week (A17).
- **Problems:** of the as-is map’s 14, 4 are resolved, 5 reduced and 5 unchanged. The unchanged ones are paper, signatures and site protocols, which stay on purpose (P3).
- **People:** no step depends on the team head. The register replaces reading the building plans, and any second administrator approves the rozdzielnik.

## Process card

| Field | Value |
| --- | --- |
| Process name | From a renovation in the plan gospodarczy to the invoices paid |
| Company and area | Spółka A, management of wspólnoty; renovation projects |
| Process owner | Administrator |
| Process customer | Wspólnota: zarząd and owners |
| Start event | Renovation in this year’s plan gospodarczy |
| End result | Every party’s invoice paid and the owners’ share charged |
| Process type | Project |
| Volume | About 15–20 balcony renovations a year per 100 buildings, other renovation types on top (A-08) |
| Cycle time | About 2.5–6.5 months, as the as-is; acceptance to owners charged under a week (A17) |
| Work time per instance | About 15–44 h of company work; as-is 20–70 h (A12) |
| Annual hours | About 225–880 h a year per 100 buildings; as-is 300–1,400 h |
| Actors | Administrator (one prepares the rozdzielnik, a second approves it), zarząd, parties (contractor; inspector when required), residents, accounting; a law firm in X-01 |
| Systems and channels | Renovation module on the Vava State Remonty database (system of record); email through a Gmail handoff; paper and scans; KSeF XML import; XLSX to accounting; resident app, posted by hand; phone. Residents answer through every channel, WhatsApp included (A-07) |
| Sources | The as-is map v1.1 and the transcript (N1, N2); Grzegorz’s decisions of 21 Dec 2026; the database export of 21 Dec 2026 |
| Status | Draft (AI), v1.0, 21 Dec 2026 |

## Stage overview

| Stage | Result | Steps | Runs |
| --- | --- | --- | --- |
| 1. Approve and choose the parties | Project open; one offer chosen per party | 1.1–1.3 | 1.2–1.3 once per party, in parallel |
| 2. Prepare the contracts | Each draft agreed with the zarząd | 2.1–2.4 | Once per party; 2.2 only when figures differ |
| 3. Sign the contracts | Every contract signed and filed | 3.1 | Once per party |
| 4. Prepare and open the works | Residents notified, obstacles chased, works opened | 4.1–4.4 | In sequence; 4.3 only for lokale with obstacles |
| 5. Carry out and accept the works | Works done; accepted m² per lokal recorded | 5.1–5.2 | Per pion |
| 6. Settle the costs | Invoices paid; owners’ share charged | 6.1–6.5 | 6.2–6.4 only when owners share the cost, alongside 6.5 |

## Improvements against the as-is

| Improvement | Steps | What changes | As-is problems |
| --- | --- | --- | --- |
| Base: the project is the record | All | The project replaces the Weston task as the record. Every step, document, decision and approved message sits on it; every action writes an event (P10). Filing joins signing. | Most handoffs get a record |
| A: one register for scope and cost | 2.1–2.3 | Lokale and m² come from the register, Czytaj reads the chosen offer, code computes the cost and compares m² per pion. One discrepancy email; Załącznik nr 1 is generated. | P-01, P-02 resolved; P-03 reduced |
| B: readiness per lokal before the works | 4.1–4.3 | One notice 2–4 weeks before the start and a reminder at T-7. Confirming is optional; answers are recorded per lokal. Owners with obstacles are chased before the works. | P-07, P-08, P-10 reduced |
| C: invoice to rozdzielnik in code | 5.2, 6.1–6.4 | Accepted m² are recorded at acceptance; the KSeF XML is parsed and matched; code computes the rozdzielnik; a second administrator approves; the XLSX goes to accounting. | P-12, P-13 resolved; P-14 reduced |

## Process diagram

![To-be process: five lanes, six stages; automated steps in green, the four-eyes approval in amber, the as-is step in grey under each box](Balcony_Renovation_ToBe_Process_Diagram.png)

The diagram is also in Balcony_Renovation_ToBe_Process_Diagram.svg. Balcony_Renovation_AsIs_vs_ToBe.png stacks the as-is over the to-be on the same column grid.

## Step register

Work is the company’s active time per execution (A12), duration the calendar time including waiting; outside roles’ work is “–”. “Person decides” is the approval gate: nothing is sent, charged or marked signed without that click (P9). Problems in brackets are reduced; a tag missing against the as-is is resolved.

| ID | Step | Performer | What happens | Tools and channels | Work / duration | Repeats | Person decides | Problems | From as-is |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1.1 | Approve and open the project | Zarząd; administrator | The zarząd consents by email. The administrator records it and opens the project from the template with its parameters: uchwała, owners’ share, signing rule from the CRM. | email; module | 10–15 min / 3–10 days (A16) |  | Zarząd consents |  | 1.1 |
| 1.2 | Collect offers | Administrator | Sends inquiries by email as today and uploads each offer to the project. | email; module | 1–4 h / 3–10 days | per party | – |  | 1.2 |
| 1.3 | Choose the offer | Zarząd | Picks the offer per party; the administrator records the choice with the zarząd’s email. | email; module | 5 min / 3–10 days | per party | Zarząd chooses |  | 1.3 |
| 2.1 | Define scope and cost (automated) | Administrator (system) | The administrator picks the piony. Lokale and balcony m² come from the register; Czytaj reads the chosen offer’s prices; code computes the cost per lokal and compares m² per pion with the offer. For the inspector, only the offer amount. | module | contractor 0.5–1.5 h, inspector 10 min / same day | per party | Administrator confirms each figure |  | 2.1 |
| 2.2 | Settle discrepancies, if figures differ | Administrator (+ zarząd) | Pisz drafts one email with the discrepancy table; the zarząd’s answer is uploaded; the settled figures are recorded with their source and locked. | module; email | 0.25–1 h / 3–10 days | contractor contract only | Administrator sends; zarząd settles | REWORK (reduced) | 2.2 |
| 2.3 | Prepare the contract | Administrator | The module generates Załącznik nr 1 and the key terms; the body comes from the standard contract (A11); Pisz drafts the cover note to the zarząd. | module; email | 0.5–1 h / 1–3 days | per party | Administrator approves |  | 2.3 |
| 2.4 | Revise the draft with the zarząd | Administrator (+ zarząd) | Works in the zarząd’s comments; each version is kept on the project. | email; module | 1–4 h per round / 4–13 days per round | 2 rounds contractor, 1 inspector | – | REWORK | 2.4 |
| 3.1 | Sign and file the contract | Administrator | Prints the contract and collects signatures on paper as today. The module tracks signatures per strona against the signing rule; the uploaded scan closes the step. | paper; scan; module | 30–75 min / 9–32 days | per party | – | MANUAL, WAIT | 3.1, 3.2 |
| 4.1 | Notify residents 2–4 weeks before the start | Administrator | Once the start date is agreed, Pisz drafts one notice: email, stairwell PDF, app text, and a call script for owners without email. At T-7 it drafts a reminder for lokale without an answer. | module; Gmail; stairwells; resident app | 15–30 min / from 2–4 weeks before the start | 1 notice, 1 reminder | Administrator approves each message | WAIT (reduced) | 4.1 |
| 4.2 | Clear the balcony; confirming is optional | Residents (administrator records) | Residents clear their balconies and may confirm through any channel. The administrator records gotowy, przeszkoda or odmowa per lokal; no answer means not checked, not blocked. | any channel; module | 1–2 min per answer / until the start | 15 balconies | – | LOSS (reduced) | 4.2 |
| 4.3 | Chase lokale with obstacles, if any | Administrator | Contacts the owners of lokale in przeszkoda or odmowa, from the first notice to the start. An odmowa opens the X-01 sub-steps. | phone; email; module | 10–30 min per owner / first notice to start | 3 owners (A-09) | Legal steps stay with people | WAIT (reduced) | 5.1, moved before the works |
| 4.4 | Open the works with a protocol | Administrator (+ contractor, inspector) | All three sign the protocol on site; the uploaded scan closes the step. | on site; paper; scan; module | 1–2.5 h / on the start date |  | – | MANUAL | 4.3 |
| 5.1 | Carry out the works | Contractor (+ inspector) | Renovates pion by pion. An obstacle found on site sets the lokal to przeszkoda and is chased during the works, as today. The contractor’s own pre-start check is not tracked. | on site | – / 2–6 weeks | per pion | – |  | 5.2 |
| 5.2 | Accept the works with protocols | Administrator (+ contractor, inspector) | Signs one protocol per pion on paper, enters the accepted m² per lokal (prefilled with the contracted m², each change with its source) and files the scans. | paper; scan; module | 1–2.5 h per protocol / acceptance day | per pion, plus X-01 | Administrator confirms accepted m² | MANUAL | 5.3 |
| 6.1 | Import and match the invoice | Administrator | Imports the KSeF XML. The module matches it to the contract by NIP and amount, flags mismatches and marks whether owners share it; Pisz drafts the note to the zarząd. | KSeF; module | 5–10 min per invoice / 0–1 day | 3 invoices | Administrator approves the note |  | 6.1 |
| 6.2 | Compute the rozdzielnik (automated), if owners pay | Administrator (system) | Code splits the shared slab cost by accepted m² and applies the owners’ share, in grosze; the preparer reviews and submits it. | module | 5–15 min / same day |  | Preparer submits |  | 6.2 |
| 6.3 | Approve the rozdzielnik, if owners pay | A second administrator | Sees only the exceptions and approves, or returns it with a comment; self-approval is blocked. Approval unlocks the XLSX. | module | 15–30 min / target 1–3 days (A17) |  | Approver approves | WAIT (reduced) | 6.3 |
| 6.4 | Charge the owners’ share, if owners pay | Administrator, then accounting | The administrator hands the approved XLSX to accounting, which charges each lokal. | XLSX; accounting system | 2–5 min per lokal / after approval | 15 lokale | – |  | 6.4 |
| 6.5 | Pay the invoice | Accounting | Pays each invoice; the payment is recorded on the project. | bank transfer; module | 10–30 min per invoice / 14–30 days | 3 invoices | – |  | 6.5 |

## H: handoffs

The to-be has 21 handoffs, against 22: the colleague’s email confirmation to accounting (as-is H-22) disappears, because approval unlocks the export. 3 keep a medium loss risk and none a high one. “Low” assumes the administrator uploads incoming mail; until the mailbox connection, that rests on habit, not on the system.

| To-be | As-is | Steps | From → to | What is passed | Channel | Loss risk |
| --- | --- | --- | --- | --- | --- | --- |
| H-01 | H-01 | 1.1 → 1.2 | Zarząd → Administrator | Consent | email; recorded on the project | low |
| H-02 | H-02 | 1.2 | Administrator → companies | Inquiries; offers come back | email; offers uploaded | low |
| H-03 | H-03 | 1.2 → 1.3 | Administrator → Zarząd | Offers per party | email; on the project | low |
| H-04 | H-04 | 1.3 → 2.1 | Zarząd → Administrator | Choice per party | email; recorded | low |
| H-05 | H-05 | 2.1 | Administrator → Contractor | Contact to prepare the contract | not stated | unknown |
| H-06 | H-06 | 2.2 | Administrator → Zarząd | Discrepancy table; settled figures come back | approved email, logged | low |
| H-07 | H-07 | 2.3 → 2.4 | Administrator → Zarząd | Draft contracts | email; versions on the project | low |
| H-08 | H-08 | 2.4 | Zarząd → Administrator | Comments on the drafts | email; uploaded | low |
| H-09 | H-09 | 3.1 | Administrator → party, Zarząd | Contracts to sign; signed copies | paper; scan on the project | low |
| H-10 | H-10 | 4.1 → 4.2 | Administrator → Residents | Notice and reminder | email, stairwell, app; logged per lokal | low |
| H-11 | H-11 | 4.2 → 4.3 | Residents → Administrator | Whether the balcony is cleared | any channel; recorded per lokal when an owner answers | medium (was high) |
| H-12 | H-12 | 4.4 → 5.1 | Administrator → Contractor | Start of works, with the opening protocol | on site; scan | low |
| H-13 | H-13 | 4.3 | Administrator → owners | Request to clear the balcony | phone; outcome recorded per lokal | low (was high) |
| H-14 | H-14 | 4.3 → 5.1 | Administrator → Contractor | Balconies made available | status per lokal; phone or email | medium (was unknown) |
| H-15 | H-15 | 5.1 → 5.2 | Contractor, inspector → Administrator | Completed works | on site | medium |
| H-16 | H-16 | 5.2 | Administrator → parties, Zarząd | Signed protocols | email; module | low |
| H-17 | H-17 | 6.1 | Parties → Administrator | Invoices | KSeF XML imported | low |
| H-18 | H-18 | 6.1 → 6.5 | Administrator → Accounting | Invoices with the KSeF record | KSeF; module | low |
| H-19 | H-19 | 6.1 | Administrator → Zarząd | Invoice information | approved note, logged | low |
| H-20 | H-20 | 6.2 → 6.3 | Preparer → second administrator | Rozdzielnik to approve | inside the module | low |
| H-21 | H-21, H-22 | 6.3 → 6.4 | Administrator → Accounting | Approved rozdzielnik | XLSX, handover logged | low |

## D: documents

Unit numbers and m² now live once in the register and flow into the annex (D-04), the protocols (D-08) and the rozdzielnik (D-10); nobody rebuilds them by hand.

| ID | Document | Made at | Signed or approved by | Format and storage | Change against the as-is |
| --- | --- | --- | --- | --- | --- |
| D-01 | Plan gospodarczy | before 1.1 | owners | not stated | none |
| D-02 | Offer, per party | 1.2 | chosen by the zarząd (1.3) | PDF on the project; the chosen one read by Czytaj | stored and read |
| D-03 | Building plans | once per building | – | – | replaced by the register after one entry per building |
| D-04 | Contractor contract | 2.3 | zarząd (2.4); contractor and two zarząd members sign (3.1) | body from the standard contract; Załącznik nr 1 and key terms generated; scan on the project | annex generated |
| D-05 | Inspector contract | 2.3 | zarząd (2.4); wspólnota and inspector sign (3.1) | key terms generated; scan on the project | key terms generated |
| D-06 | Resident notice and reminder | 4.1 | administrator approves | email, stairwell PDF, app text, call script | drafted by Pisz; reminder new |
| D-07 | Opening protocol | 4.4 | administrator, contractor, inspector | paper; scan on the project | none |
| D-08 | Protokół zdawczo-odbiorczy | 5.2 | administrator, contractor, inspector | paper; scan; accepted m² entered per lokal | figures captured as data |
| D-09 | Invoice | 6.1 | – | KSeF XML imported and matched | parsed, not retyped |
| D-10 | Rozdzielnik | 6.2 | a second administrator (6.3) | computed; XLSX to accounting | computed, four eyes |
| D-11 | Uchwała on the owners’ share | before 6.2 | owners | number, date and share held as project parameters | parameter |
| D-12 | Discrepancy email | 2.2 | administrator sends | Pisz draft, logged | new |
| D-13 | Note to the zarząd on an invoice | 6.1 | administrator approves | Pisz draft, logged | new |

## R: rules

| ID | Rule | Where it lives | Steps |
| --- | --- | --- | --- |
| R-01 | Two zarząd members sign for the wspólnota | the wspólnota’s signing rule in the CRM | 3.1 |
| R-02 | Works affecting the structure need an independent inspector | the template’s optional inspector steps | 1.2–3.1 |
| R-03 | Areas and amounts in the contract are exactly right | code computes in grosze; settled figures locked with their source | 2.1–2.3 |
| R-04 | Owners pay a share of their balcony’s slab value set by uchwała (50% here) | project parameter with the uchwała | 6.2–6.4 |
| R-05 | Nothing is sent, charged or marked signed without a person’s click | every message, approval and signature step (P9) | all |
| R-06 | The rozdzielnik’s preparer never approves it; a second administrator does | enforced in code | 6.3 |
| R-07 | Residents’ confirmation is optional; no answer means not checked, not blocked | readiness per lokal | 4.2 |
| R-08 | The first notice goes 2–4 weeks before the start, once the date is agreed; a reminder at T-7 to lokale without an answer | template step 4.1 | 4.1 |
| R-09 | The rounding difference of the rozdzielnik is handled per D9 | rozdzielnik | 6.2 |

## X: exceptions

| ID | Exception | Step | Handling |
| --- | --- | --- | --- |
| X-01 | An owner refuses the renovation of his balcony | 4.3 | The lokal goes to odmowa. Wezwanie, kancelaria and upoważnienie are tracked as sub-steps with their files, never drafted (P9). His balcony gets its own contract, protocol and invoice. |
| X-02 | A balcony is blocked on the start day and its owner never answered | 5.1 | The contractor reports it; the lokal goes to przeszkoda and is chased during the works, as today. |
| X-03 | The start date moves after the notice | 4.1 | A change-of-date notice is drafted and the reminder re-based. |
| X-04 | A correction invoice (KOR) arrives after the rozdzielnik went to accounting | 6.1–6.4 | The rozdzielnik is locked after export and the KOR flagged; a korekta is Later. |

## P: problems

What happens to each problem of the as-is map. Resolved: the cause is gone. Reduced: it still happens, less often or with a record. Unchanged: kept on purpose or out of v0.

| As-is | Tag | Problem | To-be | How |
| --- | --- | --- | --- | --- |
| P-01 | PERSON | The team head reads the building plans | Resolved | The register holds lokale and m² (2.1) |
| P-02 | MANUAL | Units and m² rebuilt for the contract | Resolved | Computed from the register and the offer (2.1) |
| P-03 | REWORK | Areas disagree with the zarząd | Reduced | One table, one round expected (2.2) |
| P-04 | REWORK | The zarząd’s comments send the draft back | Unchanged | Figures locked first; fewer rounds hoped, not counted (2.4) |
| P-05 | MANUAL | Three paper copies | Unchanged | Paper stays in v0 (P3) |
| P-06 | WAIT | Two of four zarząd signatures | Unchanged | Visible per strona, not faster (3.1) |
| P-07 | WAIT | Notices sent several times | Reduced | One notice 2–4 weeks ahead and one reminder (4.1) |
| P-08 | LOSS | Blocked balconies seen only at the start | Reduced | Optional confirmation recorded per lokal; owners with obstacles chased before the start (4.2, 4.3) |
| P-09 | MANUAL | Opening protocol scanned | Unchanged | The scan stays; uploading it closes the step (4.4) |
| P-10 | WAIT | Owners chased one by one during the works | Reduced | Chased before the works, from the obstacle list (4.3) |
| P-11 | MANUAL | Protocols scanned, sent and uploaded | Unchanged | Scans stay; reading them is the bonus protocol read |
| P-12 | MANUAL | Rozdzielnik built by hand | Resolved | Computed in code (6.2) |
| P-13 | PERSON | Validation waits on the team head | Resolved | Any second administrator approves (6.3) |
| P-14 | WAIT | Accounting waits for the confirmation | Reduced | The approval queue is visible; a person still approves (6.3) |

## A: assumptions

The as-is map’s assumptions A-01 to A-16 still hold. These are added for the to-be; all are proposed by AI and none comes from the administrator.

| ID | Assumption | If wrong | How to verify |
| --- | --- | --- | --- |
| A12 | The to-be work times in the step register | The savings figures move | Pilot event log; time diary |
| A13 | An offer gives quantities per pion, not per lokal; discrepancies are checked per pion | The check moves to lokal level: a small code change | A real offer |
| A14 | The owners’ share applies to the invoice’s slab line only, gross | Every charge changes; it is a parameter, not code | The uchwała; accounting |
| A15 | Accounting can charge from an XLSX with lokal, owner and amount | The export format changes | Accounting |
| A16 | Opening the project replaces creating the Weston task, so it adds no net work | 10–15 min of new work per project | Walk-through |
| A17 | With any second administrator allowed to approve, 6.3 closes within 1–3 working days | The tail stays long; the tool flags approvals older than 2 days | Pilot event log |

## Decisions

Taken by Grzegorz on 21 Dec 2026:

- Automated steps sit in the Administrator lane, marked green; there is no System lane.
- A second administrator approves the rozdzielnik; there is no separate approver lane.
- Residents’ confirmation is optional: no answer means not checked, not blocked.
- Notices start 2–4 weeks before the start, once the date is agreed.
- The contractor’s pre-start check is his own activity and not a step in the tool.

Still open, with recommendations in the functional document: D8 six stages in the tool, D9 rounding, D10 parallel contracting, D11 offers in v0, D12 reminders by click.

## Glossary

| Term | Meaning |
| --- | --- |
| Renovation module | The tool where a works project runs, from approval to rozdzielnik; the system of record (D4) |
| Register | The building’s lokale, piony, owners and balcony m² in the CRM, entered once per building |
| Czytaj | The AI step that reads a document into fields and shows where each value came from |
| Pisz | The AI step that drafts a message from project data, for a person to approve |
| Automated | Done by code or AI; a person confirms the result |
| Four eyes (cztery oczy) | The preparer of the rozdzielnik never approves it; a second administrator does |
| Readiness (gotowość) | A lokal’s state before the works: nie sprawdzono, gotowy, przeszkoda, odmowa, nie dotyczy |
| T-7 | Seven days before the start of the works |
| Załącznik nr 1 | The contract annex listing lokale and m² per pion, prices and cost |
| KSeF XML | The structured e-invoice from KSeF, parsed by code, not by AI |
| Zatwierdzający | The tool’s approver role; here held by a second administrator |
| Uchwała, rozdzielnik, pion, lokal, zarząd, protokół zdawczo-odbiorczy | As in the as-is map’s glossary |
