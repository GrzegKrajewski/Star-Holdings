# Steps as building blocks (decided 21 Dec 2026)

Replaces the 11 step types with one step card plus up to four add-on blocks. Goal: a new process is a template file, not new code.

## The step card (every step)

Name, goal (`opis`), how-to (`wskazowki`), track (`tor`), performer (`kto`), owner, due date, optional flag, status, files, comments, history. All editable on the project.

## The four blocks

A step switches blocks on in its template under `bloki`. Each block appears at most once per step and renders in this order.

| Block | What it does | Config |
| --- | --- | --- |
| `pola` | A few named fields saved on the step (resolution number, owners' share, chosen offer, amount, date) | list of `{klucz, etykieta, typ}`; `typ`: `tekst` (default), `liczba`, `procent`, `kwota`, `data`, `oferta` (pick one of the project's offers) |
| `email` | Write an email to a role, optionally drafted by AI, optionally with a generated document attached, optionally waiting for replies that are attached to the step | `do`: `zarzad`, `wykonawcy` (several companies from the register), `wykonawca` (the chosen one on this track), `inspektor`, `mieszkancy` (BCC to owners). `szkic_ai`: one of the 8 AI actions, or omit for a plain template. `zalacznik`: `zalacznik_nr_1`, `ogloszenie_pdf`, or omit. `odpowiedzi`: `oferty` (replies are offers: AI reads price, m², term; code builds the comparison), `podpis` (replies carry the signed document; done when every recipient's copy is in), or omit |
| `lista_lokali` | One table of the project's flats with configurable columns; code computes totals | `kolumny` from: `m2_rejestr`, `m2_umowa` (m² agreed with the board, editable, with its source), `koszt` (from the chosen offer, discrepancies flagged), `gotowosc` (ready / obstacle / refusal, channel, date), `m2_przyjete`, `glos` (for / against / abstain; totals weighted by each flat's share in the common property, `udział`) |
| `rozliczenie` | Invoice from KSeF matched to the contract (±1%), cost split per flat to the grosz, four-eyes approval, XLSX | `true` |

A step with no blocks is a plain task.

## Signing: two ways, one step

A signing step (contract, protocol) offers both ways and the person picks one on the step:

- **By email (automated):** the `email` block with `odpowiedzi: podpis` sends the document; each signed copy that comes back to the inbox is attached to the step, and the step shows which party's copy is still missing.
- **In person:** no email. The person uploads the signed scan and fills the date and place of signing.

Either way the step shows "komplet" when the signed copies are in; the person still clicks Zakończ to close it.

In the template this is the `email` block plus `podpis_osobiscie: true`, which shows the in-person option next to the email.

## Template example

```yaml
- nr: '3.1'
  nazwa: Podpisz umowę – wykonawca
  tor: Wykonawca
  opis: Umowa podpisana przez zarząd i wykonawcę.
  wskazowki:
  - Wyślij umowę do podpisu e-mailem albo podpiszcie ją osobiście i dołącz skan.
  - Gotowe, gdy podpisane egzemplarze są w projekcie.
  bloki:
    email:
      do: [zarzad, wykonawca]
      szkic_ai: pismo_umowa
      zalacznik: zalacznik_nr_1
      odpowiedzi: podpis
      podpis_osobiscie: true
```

## Tracks and contractors

Steps with `tor: Wykonawca` form the contractor track. "Dodaj wykonawcę" on the project copies that track as Wykonawca B, C, … (names get the letter, numbering continues). There is no separate two-contractor template.

## Templates

- `remont`: Remont (one contractor).
- `remont_z_inspektorem`: Remont z inspektorem (contractor and inspector tracks in parallel).
- `uchwala`: Uchwała właścicieli (draft, board check, notice to owners, votes per flat weighted by share (`udział`), result notice). It uses only the same blocks, to show reuse.
