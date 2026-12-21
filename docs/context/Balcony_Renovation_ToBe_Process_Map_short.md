# Balcony renovation at Spółka A: to-be process map, short version

Dec 21, 2026 · @Grzegorz Krajewski

*Short version, for people, v1.0. Every time is an estimate until the pilot measures it. Handoffs, documents, rules, exceptions, problems and assumptions are in the full map; what the tool must do is in the functional document.*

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
| Actors | Administrator (one prepares the rozdzielnik, a second approves it), zarząd, parties (contractor; inspector when required), residents, accounting; a law firm in X-01 |
| Systems and channels | Renovation module on the Vava State Remonty database (system of record); email through a Gmail handoff; paper and scans; KSeF XML import; XLSX to accounting; resident app, posted by hand; phone. Residents answer through every channel, WhatsApp included (A-07) |
| Status | Draft (AI), v1.0, 21 Dec 2026; short version |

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

| ID | Step | Performer | What happens | Work / duration | Person decides | Problems | From as-is |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1.1 | Approve and open the project | Zarząd; administrator | The zarząd consents by email. The administrator records it and opens the project from the template with its parameters: uchwała, owners’ share, signing rule from the CRM. | 10–15 min / 3–10 days (A16) | Zarząd consents |  | 1.1 |
| 1.2 | Collect offers | Administrator | Sends inquiries by email as today and uploads each offer to the project. | 1–4 h / 3–10 days | – |  | 1.2 |
| 1.3 | Choose the offer | Zarząd | Picks the offer per party; the administrator records the choice with the zarząd’s email. | 5 min / 3–10 days | Zarząd chooses |  | 1.3 |
| 2.1 | Define scope and cost (automated) | Administrator (system) | The administrator picks the piony. Lokale and balcony m² come from the register; Czytaj reads the chosen offer’s prices; code computes the cost per lokal and compares m² per pion with the offer. For the inspector, only the offer amount. | contractor 0.5–1.5 h, inspector 10 min / same day | Administrator confirms each figure |  | 2.1 |
| 2.2 | Settle discrepancies, if figures differ | Administrator (+ zarząd) | Pisz drafts one email with the discrepancy table; the zarząd’s answer is uploaded; the settled figures are recorded with their source and locked. | 0.25–1 h / 3–10 days | Administrator sends; zarząd settles | REWORK (reduced) | 2.2 |
| 2.3 | Prepare the contract | Administrator | The module generates Załącznik nr 1 and the key terms; the body comes from the standard contract (A11); Pisz drafts the cover note to the zarząd. | 0.5–1 h / 1–3 days | Administrator approves |  | 2.3 |
| 2.4 | Revise the draft with the zarząd | Administrator (+ zarząd) | Works in the zarząd’s comments; each version is kept on the project. | 1–4 h per round / 4–13 days per round | – | REWORK | 2.4 |
| 3.1 | Sign and file the contract | Administrator | Prints the contract and collects signatures on paper as today. The module tracks signatures per strona against the signing rule; the uploaded scan closes the step. | 30–75 min / 9–32 days | – | MANUAL, WAIT | 3.1, 3.2 |
| 4.1 | Notify residents 2–4 weeks before the start | Administrator | Once the start date is agreed, Pisz drafts one notice: email, stairwell PDF, app text, and a call script for owners without email. At T-7 it drafts a reminder for lokale without an answer. | 15–30 min / from 2–4 weeks before the start | Administrator approves each message | WAIT (reduced) | 4.1 |
| 4.2 | Clear the balcony; confirming is optional | Residents (administrator records) | Residents clear their balconies and may confirm through any channel. The administrator records gotowy, przeszkoda or odmowa per lokal; no answer means not checked, not blocked. | 1–2 min per answer / until the start | – | LOSS (reduced) | 4.2 |
| 4.3 | Chase lokale with obstacles, if any | Administrator | Contacts the owners of lokale in przeszkoda or odmowa, from the first notice to the start. An odmowa opens the X-01 sub-steps. | 10–30 min per owner / first notice to start | Legal steps stay with people | WAIT (reduced) | 5.1, moved before the works |
| 4.4 | Open the works with a protocol | Administrator (+ contractor, inspector) | All three sign the protocol on site; the uploaded scan closes the step. | 1–2.5 h / on the start date | – | MANUAL | 4.3 |
| 5.1 | Carry out the works | Contractor (+ inspector) | Renovates pion by pion. An obstacle found on site sets the lokal to przeszkoda and is chased during the works, as today. The contractor’s own pre-start check is not tracked. | – / 2–6 weeks | – |  | 5.2 |
| 5.2 | Accept the works with protocols | Administrator (+ contractor, inspector) | Signs one protocol per pion on paper, enters the accepted m² per lokal (prefilled with the contracted m², each change with its source) and files the scans. | 1–2.5 h per protocol / acceptance day | Administrator confirms accepted m² | MANUAL | 5.3 |
| 6.1 | Import and match the invoice | Administrator | Imports the KSeF XML. The module matches it to the contract by NIP and amount, flags mismatches and marks whether owners share it; Pisz drafts the note to the zarząd. | 5–10 min per invoice / 0–1 day | Administrator approves the note |  | 6.1 |
| 6.2 | Compute the rozdzielnik (automated), if owners pay | Administrator (system) | Code splits the shared slab cost by accepted m² and applies the owners’ share, in grosze; the preparer reviews and submits it. | 5–15 min / same day | Preparer submits |  | 6.2 |
| 6.3 | Approve the rozdzielnik, if owners pay | A second administrator | Sees only the exceptions and approves, or returns it with a comment; self-approval is blocked. Approval unlocks the XLSX. | 15–30 min / target 1–3 days (A17) | Approver approves | WAIT (reduced) | 6.3 |
| 6.4 | Charge the owners’ share, if owners pay | Administrator, then accounting | The administrator hands the approved XLSX to accounting, which charges each lokal. | 2–5 min per lokal / after approval | – |  | 6.4 |
| 6.5 | Pay the invoice | Accounting | Pays each invoice; the payment is recorded on the project. | 10–30 min per invoice / 14–30 days | – |  | 6.5 |
