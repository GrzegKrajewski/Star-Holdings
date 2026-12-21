# Process map template: what we capture, on one page

Dec 22, 2026 · @Grzegorz Krajewski · v1.0

*For anyone who reads or orders a process map at a portfolio company. The prompt that fills it is Process_Map_Prompt.md.*

## Why

Every process, at every company, is mapped the same way: same fields, same tags, same rules of evidence. That makes processes comparable, puts the worst problems on top, and turns each step list into a template the platform can run.

## How it works

1. **Record.** The person who runs the process talks through one real, recent case from start to end. A 10–20 minute voice note is enough. One real case beats a description of the process in general.
2. **Generate.** The prompt turns the transcript into two documents: the full map, where every claim has a source, and a short version of two or three pages for people. The short one is cut from the full one, so they never disagree.
3. **Verify.** A 30–45 minute walk-through with the same person, down the “How to verify” column of the assumptions. What she confirms becomes a fact, and the version goes up.
4. **Analyse.** Only then: cost per problem, ideas, priorities. The map describes; it doesn’t fix.

## What we capture

| Section | The question it answers |
| --- | --- |
| Summary | Where does the time go, in six lines? |
| Process card | What starts and ends it, who takes part, how often, how long? |
| Stages and diagram | What are the big blocks, and what runs in parallel or only sometimes? |
| Steps | Who does what, in which tool, with how much work and how much waiting? |
| H · Handoffs | Where does information change hands, and does anything record it? |
| D · Documents | What is produced, who signs it, where it lives, what data it carries? |
| R · Rules | Which rules apply, and which differ from client to client? |
| X · Exceptions | What goes off the happy path, and how is it handled? |
| P · Problems | Where does it hurt, with evidence? |
| A · Assumptions | What didn’t we hear, and how do we check it? |
| Glossary | What do the domain words mean? |

## Three rules of evidence

- **A fact is what the person who runs the process said,** with a timestamp: F[N2 04:24].
- **Everything else is an assumption,** including answers from managers and founders, with who proposed it and how to verify it.
- **Numbers are estimates until measured.** They come as ranges, set per task class (one document, preparing something, waiting for an outside party, a meeting), so one measurement corrects many steps.

## Five problem tags

| Tag | What we see | Where the analysis looks next |
| --- | --- | --- |
| WAIT | Work stops for a signature, decision or reply | Visible status, reminders, parallel work |
| REWORK | Work goes back for corrections | One shared source for the data |
| MANUAL | Retyping, hand calculation, print-sign-scan | Compute or generate it |
| PERSON | Only one person knows how | Guidance built into the step |
| LOSS | Information is missing or invisible | A system of record with a log |

## Why it carries over to the next company

- Step names are generic (“Get the contract signed”), so every map is also a first draft of a platform template.
- Rules marked “varies by client” become settings, not code.
- Steps touching money, legal or personal data are marked, so any redesign knows where a person must approve.
- Nothing in the prompt names a company or a process. Only the inputs change.
