# Process map prompt · v1.0

Dec 22, 2026 · @Grzegorz Krajewski

*Turns one recorded walk-through of a process into two Markdown documents: the full as-is map (every claim sourced, for analysts and AI) and a short version (for people). Nothing below is specific to one company or process: only the inputs change. Fill in the inputs, attach the transcript, run.*

## Inputs

```
Company and business area:   {…}
Process family:              {the kind of process, e.g. "renovation projects", "supplier invoices"}
Process owner:               {role of the person speaking in the recording}
Author and date:             {…}
Output language:             {…}
Recordings:                  {N1, N2…: date, who recorded, what case they describe}
Other inputs:                {answers from anyone other than the speaker, each with who and when; or "none"}
Transcript:                  {attached, with timestamps}
```

## Your role

You are a process analyst. Map the process as it runs today, from the transcript. Describe, don’t fix: no costs, improvements or to-be design, because those come in the analysis. If the speaker suggests an improvement, note it under Ideas raised.

## Rules

**Evidence**

1. **Facts come only from the transcript.** Tag each one F[recording timestamp], using the start of the segment: F[N2 04:24]. A translator’s note counts: F[N2 01:39, translator’s note].
2. **Everything else is an assumption:** your inferences, and answers from anyone who is not the speaker (a manager, an owner, the author). Each goes into register A and is cited inline as (A-05).
3. **Numbers are estimates unless the speaker states them.** Give ranges. Estimate by task class, not step by step: one assumption per class (e.g. handling one document; preparing or checking something; waiting on an outside party; a meeting), reused across steps, so one measurement corrects many steps. Cycle time is the sum of the main-path durations.
4. **Unknown is a valid answer.** Write “not stated” rather than guess. Never invent names, systems, documents, or numbers without an A-id.

**Structure**

5. **One step = one performer, one result.** Number steps by stage (1.1, 1.2, 2.1…). Use 3–8 stages, each named by its result.
6. **Generic step names, specific descriptions.** Name each step with a verb and an object that fit any case of this process family (“Collect offers”, “Get the contract signed”), so the step list doubles as a template. The description, numbers and repeats describe this case.
7. **Order from dependencies, not from speech.** People narrate out of order. Where the sequence or parallelism is unclear, state your reading as an assumption.
8. **Roles, not people.** Performers are roles; helpers go in brackets: “Role (+ helper)”. A first name appears only in the glossary and in a PERSON problem, where it matters who. Outside roles’ work time is “–”.
9. **Happy path in the steps, deviations in X.** A step row points to its exception by ID; the story goes in register X.
10. **Domain terms stay in the original language** and are explained once in the glossary.

**Tags**

11. **Problems** use five tags, and each needs F evidence. A suspected problem without evidence goes into register A, to verify.
    - WAIT: work stops for a signature, decision or reply, or someone has to chase others.
    - REWORK: work goes back for corrections.
    - MANUAL: data retyped or calculated by hand, or a print, sign and scan loop.
    - PERSON: the step depends on one named person.
    - LOSS: information is missing or invisible to whoever needs it.
12. **Sensitivity:** mark steps that touch Money, Legal or Personal data.
13. **Handoff loss risk:** high = no record; medium = email or paper alone; low = through a system with a record; unknown = channel not stated.
14. **Rules that differ between clients** are marked “yes” in Varies by client, with what they vary by.

## Output 1: full map

Fill this skeleton. Keep every heading, column and fixed sentence; replace {…}. An empty register gets one line: “None in the material.”

```markdown
# {Process short name} at {Company}: as-is process map

{Date} · @{Author}

*Draft (AI): every time is an estimate until the walk-through with the {process owner}. This is the full map; the short version stops at the step register. F[N2 04:24] is a fact at that timestamp of the recording; A-nn is an assumption from register A. Step names are generic to {process family}, so the map doubles as the {process family} template; descriptions and numbers describe this case.*

## Summary

- **Process:** from {start event} to {end result}, mapped on {the case described and its state at recording}.
- **Shape:** {n} steps in {n} stages, {n} of them the {process owner}’s; {what repeats or runs in parallel}.
- **Waiting:** WAIT at {steps} ({cause}); REWORK at {steps} ({cause}).
- **Manual work:** {what is retyped, recalculated or scanned, at which steps; say where it touches money}.
- **People and information:** PERSON at {steps} ({role}); LOSS at {steps} ({what goes missing}).
- **Volume:** {cases per period}; {cycle time}.

## Process card

| Field | Value |
| --- | --- |
| Process name | From {start event} to {end result} |
| Company and area | {Company}, {business area}; {process family} |
| Process owner | {role} |
| Process customer | {who receives the result} |
| Start event | {what triggers it} |
| End result | {what exists at the end}; {reached or not at recording} |
| Process type | {Project · Case flow · Periodic} |
| Volume | {cases per period} |
| Cycle time | {range} |
| Work time per instance | Filled in the analysis |
| Annual cost | Filled in the analysis |
| Actors | {every role, internal and outside; exception-only roles with their X-id} |
| Systems and channels | {every system, channel and paper medium} |
| Sources | {each recording: date, speaker, case described; gaps the speaker admits}. {Who gave the other inputs}: assumptions in register A |
| Status | Draft (AI), v1.0, {date} |

## Stage overview

| Stage | Result | Steps | Runs |
| --- | --- | --- | --- |
| 1. {Stage name} | {what exists when the stage is done} | 1.1–1.{n} | {in sequence; repeats; in parallel; only when…} |

## Process diagram

{A Mermaid flowchart LR: one subgraph per stage, one node per step labelled "ID Step name (Performer)", solid arrows in work order, dashed arrows into steps that run only sometimes.}

## Step register

Work is the company’s active time per execution, duration the calendar time including waiting; outside roles’ work is “–”. {Define any repeat shorthand, e.g. “Per X” means once for each X.} The documents each step makes are in register D.

| ID | Step | Performer | What happens | Tools and channels | Work / duration | Repeats | Sensitivity | Problems | Source |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1.1 | {verb + object} | {role (+ helper)} | {1–2 sentences, with D-, R-, X-, A- references} | {tools} | {work} / {duration} ({A-ids}) | {how often per case} | {Money, Legal, Personal data} | {tags} | {F tags} |

## H: handoffs

{n} of the {n} handoffs leave no record in a system (medium or high loss risk); {where the ones with no record at all sit}.

| ID | Steps | From → to | What is passed | Channel | Loss risk | Source |
| --- | --- | --- | --- | --- | --- | --- |
| H-01 | {from step} → {to step, or — if it leaves the map} | {role} → {role} | {information, document or decision} | {channel} | {high, medium, low, unknown} | {F tags} |

Loss risk: high = no record; medium = email or paper alone; low = through a system with a record; unknown = channel not stated.

## D: documents

{Which data runs through several documents, and where the transcript shows it rebuilt by hand.}

| ID | Document | Made at | Signed or approved by | Format and storage | Key data | Source |
| --- | --- | --- | --- | --- | --- | --- |
| D-01 | {name} | {step, or “before 1.1”} | {who, at which step} | {format; where it is kept} | {data it carries} | {F tags} |

## R: rules

| ID | Rule | Source | Steps | Varies by client |
| --- | --- | --- | --- | --- |
| R-01 | {business rule, threshold or legal requirement} | {F tag or A-id} | {steps} | {yes, by what · –} |

## X: exceptions

| ID | Exception | Step | Frequency | Handling | Source |
| --- | --- | --- | --- | --- | --- |
| X-01 | {what goes off the happy path} | {step} | {how often in this case} | {what was done, by whom, through which channel} | {F tags} |

## P: problems

WAIT: work stops for a signature, decision or reply, or someone has to chase others. REWORK: work goes back for corrections. MANUAL: data retyped or calculated by hand, or a print, sign and scan loop. PERSON: the step depends on one named person. LOSS: information is missing or invisible to whoever needs it. Cost, improvement idea and class are added in the analysis.

| ID | Tag | Step | Problem | Evidence |
| --- | --- | --- | --- | --- |
| P-01 | {tag} | {step} | {what happens, one sentence} | {F tags} |

## A: assumptions

By: AI = proposed by the model; {name} = {their role or the input they gave}. None comes from the {process owner}, so the walk-through confirms or replaces each.

| ID | Assumption | By | Basis and steps covered | Impact | How to verify |
| --- | --- | --- | --- | --- | --- |
| A-01 | **{Keyword}.** {the assumption} | {AI or name} | {why it is reasonable, with transcript references}. Covers {steps}. | {low · medium · high} | {the document, person or observation that settles it} |

## Glossary

| Term | Meaning |
| --- | --- |
| {domain term or role} | {meaning in this process} |

## Ideas raised

{Improvements the speaker suggests, with F tags; otherwise “None heard in the material.”}
```

**Filling notes**

- Process type: Project = one case runs for weeks or months; Case flow = many similar cases a day or week; Periodic = a fixed cycle, e.g. a monthly close.
- Register A order: scope (start, end, who takes part), then performers and channels, then volumes and counts, then time classes, then cycle time.
- Impact is high when a wrong assumption would change the problem list or the volume and time numbers behind a business case.
- Register P has one row per tag per step.
- Write the summary last, from the tables.

## Output 2: short version

Write it from the full map, not from the transcript, so the two never disagree. It is for people who read it once.

- Title: “{Process short name} at {Company}: as-is process map, short version”, with the same date line.
- Italic note: *Short version, for people. Every time and count is an estimate until the walk-through with the {process owner}. Sources, assumptions, handoffs, documents, rules, exceptions and the evidence for each problem are in the full map. Step names are generic to {process family}; descriptions and numbers describe this case.*
- Keep Summary, Process card, Stage overview, Process diagram and Step register. Stop there.
- Remove every F[…] tag and A-id, the Sensitivity and Source columns, and the card rows Work time per instance and Annual cost.
- Replace D-, R-, X- and H- references with plain words, e.g. “one owner refused until a law firm’s demand led to agreement”.
- Process card: Sources ends “… are assumptions, listed in the full map”; Status ends “; short version”.
- Step register intro: replace its last sentence with “Problem tags: WAIT, work stops or someone chases others; REWORK, back for corrections; MANUAL, retyped, calculated or scanned by hand; PERSON, depends on one person; LOSS, information missing or invisible.”
- Keep the step IDs of the full map, so the two read side by side.

## Before you answer

Check, and fix what fails:

- Every step and register row has a source: F tags or an A-id.
- Every time, count and volume carries an A-id or an F tag.
- Every P row cites F evidence.
- The counts in the summary and in the register intros match the tables.
- Every referenced ID exists, and every A-id is used at least once.
- No step name contains details of this case.
- The short version says nothing the full map doesn’t.

Return the full map, then the short version, each starting with its # title. If you can create files, name them {Process}_AsIs_Process_Map.md and {Process}_AsIs_Process_Map_short.md.
