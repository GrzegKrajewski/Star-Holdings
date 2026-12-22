# Demo cases (plan for the seed, 21 Dec 2026)

Templates: `presets/next/remont.yaml`, `remont_z_inspektorem.yaml`, `uchwala.yaml` (format: `docs/BLOCKS.md`).
Demo clock: **2027-05-17**. Inactivity threshold: **5 days**. Users: **Bolek Mazur** (B), **Lolek Kowal** (L), admin.
Names, companies and flats come from the synthetic register (`db/crm_data.py`). Every file named below is made by
`python -m demo.make_documents` into `demo/dokumenty/` and listed in `manifest.json` under `sprawy` (with case,
step, who added it and when, and for signed files how they were signed).

Rule for every case: a step that is done or in progress has its content (fields, files, a comment, dates, owner).
Not-started steps have an owner and, where useful, a due date. Nothing done is empty.

## The board on 17 May 2027

| Code | Project | Template | Owner | Column | Why it is there |
| --- | --- | --- | --- | --- | --- |
| **L16** | Remont balkonów – WM Lipowa 14, bud. B (Lipowa 16), piony 1–4 | Remont + Wykonawca B | L | Nie rozpoczęte | **Full case.** Planned, nothing started; two contractor tracks |
| **G27** | Remont balkonów – WM Grabowa 27, piony 1–2 | Remont z inspektorem | B | W toku | **Full case.** Stages 1–5 done, 6.1 open (beat 7) |
| **L14** | Remont balkonów – WM Lipowa 14, piony 3–5 | Remont z inspektorem | B | Zablokowane | **Hero.** "brak ruchu 6 dni" (beats 2–5, 8) |
| **S3** | Remont balkonów – WM Sasanki 3, piony 1–3 | Remont | L | Zakończone | **Full case.** Every step done, contract signed by email |
| J8 | Remont balkonów – WM Jaśminowa 8, piony 1–5 | Remont | B | W toku | Filler: stage 4 for beat 6, contract signed by email |
| UCH | Uchwała nr 3/2027 – WM Jaśminowa 8, fundusz remontowy | Uchwała właścicieli | L | W toku | Filler: the second process; votes coming in |
| S5 | Remont balkonów – WM Sasanki 3, bud. B (Sasanki 5), piony 1–6 | Remont | B | Zablokowane | Filler: blocked by hand with a reason |

Signing, both ways shown: **in person** – G27 3.1, 3.2 (contract scans with date and place) and every protocol
(4.5, 5.2 in G27 and S3); **by email** – J8 3.1 and S3 3.1 (each party's signed copy came back to the inbox).

Last event per project (decides the column): L14 11 May 15:30 (6 days, blocked); G27 14 May; J8 15 May; UCH 16 May.
S5 is blocked by hand; L16 has not started; S3 is finished.

Step owners: everything belongs to the project owner unless the table says otherwise.

---

## L14 – Zablokowane (hero)

Remont z inspektorem · WM Lipowa 14, bud. A (ul. Lipowa 14) · piony 3–5, piętra 1–5 · 15 lokali, 72,75 m² ·
created 10 May 2027 09:30 by B · planned start 1 Jul 2027. Contractor track: AI inquiry, offers from the inbox,
board's choice (as today). Inspector track (owner L): searched by hand – two quotes uploaded, notes, the board's choice.

| Step | Status | Owner | Dates | Fields | Files | Comments |
| --- | --- | --- | --- | --- | --- | --- |
| 1.1 Zatwierdź remont z zarządem | done | B | started 10.05 09:40, done 11.05 10:30 | Numer uchwały 4/2027 · Data 2027-05-06 · Udział właścicieli 50 % · Budżet 85 000,00 zł | `uchwala_zarzadu_4-2027_lipowa14.pdf` (10.05 09:40) | B 11.05: "Zarząd potwierdził też e-mailem; budżet z planu gospodarczego 2027." |
| 1.2 Zbierz oferty – wykonawca | not started | B | due 14.05 (overdue) | – | – | – (beat 3 does it live) |
| 1.3 Prześlij porównanie ofert zarządowi | not started | B | due 21.05 | – | – | – (beat 4) |
| 1.4 Zarząd wybiera wykonawcę | not started | B | due 28.05 | – | – | – (beat 5: pick Fasadex) |
| 1.5 Zbierz oferty – inspektor | done | L | started 10.05 11:00, done 10.05 16:10 | – | `oferta_inspektor1_lipowa14.pdf` (Inspekt-Bud, 6 500 zł netto, 10.05 12:10) · `oferta_inspektor2_lipowa14.pdf` (Nadzór Techniczny, 5 800 zł netto, 10.05 15:45) | L 10.05 11:05: "Dzwoniłem do trzech inspektorów; Kontrola Budowlana Piotr Gil nie ma terminów do września." · L 10.05 16:00: "Nadzór Techniczny: wizyty co 10 dni. Inspekt-Bud: co tydzień i na wezwanie. Obie wyceny wysłane zarządowi." |
| 1.6 Zarząd wybiera inspektora | done | L | done 11.05 15:30 | Inspektor: Nadzór Techniczny Elżbieta Sowa · Wynagrodzenie 5 800,00 zł · Data 2027-05-11 | `email_zarzad_wybor_inspektora_lipowa14.pdf` (11.05 15:25) | L 11.05: "Zarząd chce inspektora przy każdym odbiorze zbrojenia – dopisać do umowy." |
| 2.1–6.3 | not started | B (2.4, 3.2: L) | 2.1 due 4.06 | – | – | – |

## G27 – W toku (stage 6, beat 7)

Remont z inspektorem · WM Grabowa 27, bud. A (ul. Grabowa 27) · piony 1–2, piętra 1–7 · 14 lokali, 62,65 m² ·
created 18 Nov 2026 by B · works 15 Mar – 26 Apr 2027. Contractor BetonTech Sp. z o.o. (UM/GRA/2027/02,
40 722,50 zł netto, VAT 8 %), inspector Kontrola Budowlana Piotr Gil (UM/GRA/2027/03, 4 200,00 zł netto, VAT 23 %).

| Step | Status | Dates | Fields | Files | Comments |
| --- | --- | --- | --- | --- | --- |
| 1.1 Zatwierdź remont z zarządem | done | 19.11.2026 | 11/2026 · 2026-11-12 · 50 % · 70 000,00 zł | `uchwala_zarzadu_11-2026_grabowa27.pdf` | B: "Uchwała zarządu podpisana na zebraniu 12.11." |
| 1.2 Zbierz oferty – wykonawca | done | e-mail sent 20.11 to BetonTech, Renowa, Murex; done 3.12 | – (offers: 650 / 720 / 690 zł/m²) | `oferta_wykonawca4_grabowa27.pdf` (30.11) · `oferta_wykonawca5_grabowa27.pdf` (1.12) · `oferta_wykonawca1_grabowa27.pdf` (2.12) | B: "Renowa liczy rusztowanie osobno (3 200 zł)." |
| 1.3 Prześlij porównanie ofert zarządowi | done | e-mail sent 4.12 | – | (the sent e-mail) | – |
| 1.4 Zarząd wybiera wykonawcę | done | 10.12 | Oferta: BetonTech, 650 zł/m² · 2026-12-10 | `email_zarzad_wybor_grabowa27.pdf` | B: "Zarząd chce kary 0,1 % dziennie." |
| 1.5 Zbierz oferty – inspektor | done | 2.12 | – | `oferta_inspektor3_grabowa27.pdf` (4 200 zł) · `oferta_inspektor1_grabowa27.pdf` (4 800 zł) | B: "Obie wyceny telefonicznie, potwierdzone e-mailem." |
| 1.6 Zarząd wybiera inspektora | done | 10.12 | Kontrola Budowlana Piotr Gil · 4 200,00 zł · 2026-12-10 | `email_zarzad_wybor_grabowa27.pdf` (same e-mail) | – |
| 2.1 Ustal zakres i koszt | done | 12.01.2027 | list: 14 lokali, m² z rejestru, koszt 40 722,50 zł | – | B: "Zakres zgodny z ofertą, bez balustrad." |
| 2.2 Uzgodnij rozbieżności (opt.) | skipped | 12.01 | – | – | reason: "Metraże z oferty zgodne z rejestrem" |
| 2.3 Przygotuj umowę – wykonawca | done | 29.01 | UM/GRA/2027/02 · 40 722,50 zł | `projekt_umowy_UM-GRA-2027-02.pdf` | cover letter e-mail to zarząd sent 29.01 |
| 2.4 Przygotuj umowę – inspektor | done | 29.01 | UM/GRA/2027/03 · 4 200,00 zł | `projekt_umowy_UM-GRA-2027-03.pdf` | – |
| 2.5 Uzgodnij umowy z zarządem | done | 10.02 | – | – | B 3.02: "Zarząd: kara 0,1 % zamiast 0,05 % – poprawione." · B 10.02: "Zarząd akceptuje obie umowy." |
| 3.1 Podpisz umowę – wykonawca | done, **in person** | 15.02 | signed 2027-02-15, świetlica wspólnoty, ul. Grabowa 27 | `umowa_UM-GRA-2027-02_podpisana.pdf` | – |
| 3.2 Podpisz umowę – inspektor | done, **in person** | 15.02 | same date and place | `umowa_UM-GRA-2027-03_podpisana.pdf` | – |
| 4.1 Zawiadom mieszkańców | done | 22.02 (e-mail to owners sent) | Data startu 2027-03-15 | `ogloszenie_grabowa27.pdf` | – |
| 4.2 Zbierz gotowość lokali | done | 23.02–12.03 | all 14 gotowy: 10 e-mail, 3 telefon (lok. 9, 14, 15 have no e-mail), lok. 10 przeszkoda → gotowy 10.03 | – | – |
| 4.3 Wyślij przypomnienie (opt.) | skipped | 8.03 | – | – | reason: "Wszyscy odpowiedzieli przed T-7" |
| 4.4 Usuń przeszkody (opt.) | done | 10.03 | – | – | B: "Lok. 10 (Henryk Stępień): antena zdjęta, potwierdzone telefonicznie." |
| 4.5 Podpisz protokół otwarcia robót | done, **in person** | 15.03 | signed 2027-03-15, plac budowy | `protokol_otwarcia_grabowa27.pdf` | – |
| 5.1 Prowadź roboty | done | 26.04 | Rozpoczęcie 2027-03-15 · Zakończenie 2027-04-26 | – | B 2.04: "Inspektor odebrał zbrojenie pionu 1." · B 19.04: "Pion 2: ubytek płyty przy lok. 8." |
| 5.2 Odbierz roboty | done, **in person** | 29.04 | m² przyjęte: lok. 8 = 4,70 (umowa 5,10), the rest as contract; total 62,25 m² | `protokol_odbioru_grabowa27.pdf` | – |
| 6.1 Rozlicz faktury | **in progress** | invoices loaded 14.05 · due 20.05 | invoice BetonTech shared with owners | `faktura_wykonawca4_grabowa27.xml`, `faktura_inspektor3_grabowa27.xml` (existing) | B 14.05: "Faktury zgodne z umowami." |
| 6.2 Poinformuj zarząd | not started | – | – | – | – |
| 6.3 Zapłać faktury | not started | – | – | – | – |

## S3 – Zakończone

Remont · WM Sasanki 3, bud. A (ul. Sasanki 3) · piony 1–3, piętra 1–4 · 12 lokali · created 14 Apr 2026 by L ·
works 1 Sep – 16 Oct 2026 · contractor Renowa Budownictwo Sp. j., UM/SAS/2026/04, 61 088,00 zł netto, VAT 8 %.
Finished 6 Nov 2026.

| Step | Status | Dates | Fields | Files | Comments |
| --- | --- | --- | --- | --- | --- |
| 1.1 Zatwierdź remont z zarządem | done | 15.04.2026 | 3/2026 · 2026-04-08 · 50 % · 75 000,00 zł | `uchwala_zarzadu_3-2026_sasanki3.pdf` | – |
| 1.2 Zbierz oferty – wykonawca | done | e-mail 22.04; done 8.05 | – (670 / 700 zł/m²) | `oferta_wykonawca5_sasanki3.pdf` · `oferta_wykonawca1_sasanki3.pdf` | L: "Fasadex nie odpowiedział." |
| 1.3 Prześlij porównanie ofert | done | e-mail 8.05 | – | (sent e-mail) | – |
| 1.4 Zarząd wybiera wykonawcę | done | 20.05 | Renowa, 670 zł/m² · 2026-05-20 | `email_zarzad_wybor_sasanki3.pdf` | – |
| 2.1 Ustal zakres i koszt | done | 2.06 | 12 lokali, koszt 61 088,00 zł | – | – |
| 2.2 Uzgodnij rozbieżności (opt.) | skipped | 2.06 | – | – | "Metraże z oferty zgodne z rejestrem" |
| 2.3 Przygotuj umowę | done | 16.06 | UM/SAS/2026/04 · 61 088,00 zł | `projekt_umowy_UM-SAS-2026-04.pdf` | – |
| 2.4 Uzgodnij umowę z zarządem | done | 30.06 | – | – | L: "Bez uwag zarządu." |
| 3.1 Podpisz umowę | done, **by email** | sent 6.07; back: wykonawca 8.07, zarząd 13.07 | – | `umowa_UM-SAS-2026-04_podpis_wykonawca.pdf` · `umowa_UM-SAS-2026-04_podpis_zarzad.pdf` | – |
| 4.1 Zawiadom mieszkańców | done | 10.08 | Data startu 2026-09-01 | `ogloszenie_sasanki3.pdf` | – |
| 4.2 Zbierz gotowość lokali | done | 11–28.08 | all 12 gotowy (lok. 10, 12 by phone, no e-mail) | – | – |
| 4.3 Wyślij przypomnienie (opt.) | done | 25.08 | – | (sent to lok. 8 and 14) | – |
| 4.4 Usuń przeszkody (opt.) | skipped | 28.08 | – | – | "Brak przeszkód" |
| 4.5 Podpisz protokół otwarcia | done, **in person** | 1.09 | 2026-09-01, plac budowy | `protokol_otwarcia_sasanki3.pdf` | – |
| 5.1 Prowadź roboty | done | 16.10 | 2026-09-01 · 2026-10-16 | – | L: "Pion 3 skończony tydzień przed terminem." |
| 5.2 Odbierz roboty | done, **in person** | 20.10 | all m² as contract | `protokol_odbioru_sasanki3.pdf` | – |
| 6.1 Rozlicz faktury | done | invoice 26.10; computed L 3.11, approved B 4.11 | shared with owners | `faktura_wykonawca5_sasanki3.xml` · rozdzielnik XLSX (made by the app during the seed) | – |
| 6.2 Poinformuj zarząd | done | 5.11 | – | (sent e-mail) | – |
| 6.3 Zapłać faktury | done | 6.11 | Data zapłaty 2026-11-06 | – | L: "Zapłacone przez księgowość." |

## L16 – Nie rozpoczęte

Remont · WM Lipowa 14, bud. B (ul. Lipowa 16) · piony 1–4, piętra 1–10 · 40 lokali · created 14 May 2027 13:00
by L · planned start 1 Sep 2027. Right after creation L clicked **Dodaj wykonawcę**: track "Wykonawca A" (płyty) and
"Wykonawca B" (balustrady); B owns Wykonawca B's steps. No step started, so no files yet (a file would start the step).

| Step | Owner | Due |
| --- | --- | --- |
| 1.1 Zatwierdź remont z zarządem | L | 24.05 |
| 1.2 / 1.3 / 1.4 – Wykonawca A | L | 31.05 / 7.06 / 14.06 |
| 1.5 / 1.6 / 1.7 – Wykonawca B (copies of 1.2–1.4) | B | 31.05 / 7.06 / 14.06 |
| 2.x–6.x | L (Wykonawca B's 2.x and 3.x: B) | – |

## Fillers

**J8 – W toku, stage 4 (beat 6).** Remont · WM Jaśminowa 8 · piony 1–5, piętra 1–3 · 15 lokali · created
2 Feb 2027 by B · start 7 Jun 2027 · Fasadex s.c., UM/JAS/2027/03, 61 476,00 zł netto.

| Step | Status | Content |
| --- | --- | --- |
| 1.1 | done 3.02 | 2/2027 · 2027-01-26 · 50 % · 60 000,00 zł · `uchwala_zarzadu_2-2027_jasminowa8.pdf` |
| 1.2 | done 19.02 | `oferta_wykonawca2_jasminowa8.pdf` (640 zł/m²), `oferta_wykonawca3_jasminowa8.pdf` (760 zł/m²) |
| 1.3 | done 19.02 | sent e-mail to zarząd |
| 1.4 | done 24.02 | Fasadex · `email_zarzad_wybor_jasminowa8.pdf` (fills the gap seen today: 1.4 was empty) |
| 2.1 / 2.2 | done 3.03 / skipped | 15 lokali, 61 476,00 zł / "Metraże zgodne z rejestrem" |
| 2.3 / 2.4 | done 17.03 / 31.03 | UM/JAS/2027/03 · `projekt_umowy_UM-JAS-2027-03.pdf` / B: "Zarząd akceptuje bez zmian." |
| 3.1 | done 28.04, **by email** | sent 14.04; `umowa_UM-JAS-2027-03_podpis_wykonawca.pdf` (16.04), `umowa_UM-JAS-2027-03_podpis_zarzad.pdf` (28.04) |
| 4.1 | **in progress** since 10.05, due 17.05 | Data startu 2027-06-07; a first short e-mail went to owners on 10.05; the formal notice with the stairwell PDF is drafted live in beat 6 |
| 4.2 | **in progress** since 11.05 | 9 gotowy · 3 no answer (lok. 8, 14, 25) · przeszkoda: lok. 6 Barbara Woźniak (zabudowa, zdemontuje do 31.05), lok. 11 Adam Duda (antena) · odmowa: lok. 16 Michał Pawlak · lok. 21 (no e-mail) by phone |
| 4.3 (opt.) | in progress | plain reminder draft waiting in Do zatwierdzenia |
| 4.4 (opt.) – 6.3 | not started | – |

**UCH – W toku, the second process.** Uchwała właścicieli · WM Jaśminowa 8 · all 64 lokale (votes weighted by
udział) · created 28 Apr 2027 by L · "w sprawie zmiany wysokości zaliczki na fundusz remontowy" (2,00 → 2,80 zł/m²
from 1 Jul 2027, for balconies in piony 6–16).

| Step | Status | Content |
| --- | --- | --- |
| 1.1 Przygotuj projekt uchwały | done 30.04 | Numer 3/2027 · W sprawie: zmiany wysokości zaliczki na fundusz remontowy · `projekt_uchwaly_3-2027_jasminowa8.pdf` |
| 1.2 Uzgodnij projekt z zarządem | done 4.05 | e-mail to zarząd 30.04 · Data akceptacji 2027-05-04 · `email_zarzad_akceptacja_uchwaly_jasminowa8.pdf` |
| 2.1 Zawiadom właścicieli | done 5.05 | Termin 2027-05-21 · e-mail to owners 5.05 · `zawiadomienie_uchwala_3-2027_jasminowa8.pdf`, `karta_glosowania_3-2027_jasminowa8.pdf` |
| 3.1 Zbierz głosy | **in progress**, last vote 16.05 | 39 of 64 voted: za 32 (49,24 % udziałów), przeciw 4 (6,98 %), wstrzymuje 3 (4,91 %) – "za" is one vote short of a majority. Per-lokal votes, channel and date in `manifest.json` → `uchwala_glosy`. `karty_glosowania_skan_jasminowa8.pdf` (paper cards of lok. 21, 50, 54, uploaded 14.05) |
| 3.2 Przypomnij o głosowaniu (opt.) | not started, due 18.05 | – |
| 4.1 / 4.2 | not started | – |

**S5 – Zablokowane by hand.** Remont · Sasanki 5, piony 1–6 · created 12 Apr 2027 by B · 1.1 in progress since
20 Apr: Udział 50 %, Budżet 48 000,00 zł (estimate), `email_zarzad_wstrzymanie_sasanki5.pdf` (3.05), comment B 3.05:
"Czekamy na uchwałę właścicieli o finansowaniu." Blocked 3 May 09:00, reason: "Czekamy na uchwałę o finansowaniu
z funduszu remontowego". 1.1 due 30.04 (overdue).

---

## Demo script (APP_SPEC §14) on these cases

The live demo now follows one happy path (APP_SPEC §14): L14 1.2–1.4, then G27 6.1 from Oblicz to Przekaż do
księgowości, then Dane and the Uchwała. The beats below stay in `demo/rehearse.py` as extra checks.

| # | Beat | Case and step | Edit to the script |
| --- | --- | --- | --- |
| 1 | Start as Bolek | Moje zadania: L14 1.2 (overdue), S5 1.1 (overdue), J8 4.1 (due today), G27 6.1, J8 4.2; Do zatwierdzenia: J8 4.3 draft; Ostatnie zmiany: G27 invoices, J8 readiness (UCH steps belong to Lolek) | none |
| 2 | Projekty; Nowy projekt | L14 in Zablokowane "brak ruchu 6 dni", S5 with its reason. New project from **Remont z inspektorem** | template name; optional 5 s: "Dodaj wykonawcę" on the new project adds Wykonawca B |
| 3 | AI inquiry | L14 **1.2 Zbierz oferty – wykonawca** | step name only |
| 4 | Sprawdź skrzynkę, comparison, summary | offers land on L14 **1.2** (comparison shown there); **1.3** = AI summary e-mail to the board, Wyślij | offers now attach to 1.2, not 1.3 |
| 5 | Register m², discrepancy | L14 **1.4**: pick Fasadex (one click), then **2.1** (pion 4 flagged) and **2.2** (AI e-mail) | add the one click in 1.4 so 2.1 has prices |
| 6 | Notice, readiness, phone | J8 **4.1** (AI notice: e-mail + stairwell PDF), **4.2** (9 / 3 / 2 / 1), Dane: lok. 16 Michał Pawlak's phone | none; optional 10 s: J8 3.1 shows the contract signed by e-mail |
| 7 | Rozdzielnik, four eyes, XLSX | G27 **6.1 Rozlicz faktury** | "stage 6" → "step 6.1"; optional 10 s: G27 3.1 shows the in-person scan with date and place |
| 8 | Back to Projekty | L14 now in W toku; open **UCH**: same step card, votes per lokal, 49,24 % za | +0:15 for the reuse proof (beat 8 becomes 0:45; total 9:15) |

APP_SPEC §12 then reads: seven projects (as above); the demo project L14 is at stage 1 with 1.1 and the inspector
track (1.5, 1.6) done; the stage-4 project is J8; the stage-6 project is G27.

## Open questions

1. **Stages for Uchwała.** `app/presets.py` checks that every template uses the six renovation stages. Uchwała has its
   own four (Projekt uchwały, Zawiadomienie właścicieli, Głosowanie, Wynik). The engine should take stage names from the
   template.
2. **Uchwała scope.** The project covers every lokal of the wspólnota (64 at Jaśminowa 8), not a few piony; `mieszkancy`
   means the owners of the project's lokale and `glos` weights by `crm.lokal.udzial`. The Nowy projekt form needs
   "all piony" (or the template says `zakres: wspolnota`).
3. **AI prompts outside renovation.** UCH 3.2 uses `szkic_ai: przypomnienie`, today written for balconies. Either the
   prompt takes the step's goal and due date, or UCH 3.2 drops `szkic_ai` (plain template).
4. **AI cache.** Offers now land on step 1.2, so the stored inbox-triage answer (it names step 1.3) needs a fresh live
   run and `python -m app.ai.client export`. *Done: triage, offer summary and notice re-recorded; the rehearsal passes
   in cache_only.*
5. **Agreed m² (2.2).** No block column edits contract m². Proposal: the 2.1 list lets you correct m² until 2.1 is done;
   2.2 only carries the e-mail and the board's answer.
6. **Hand-gathered inspector quotes** are files, not offer rows, so 1.6 uses text and amount fields instead of
   `typ: oferta`. Fine for the demo; "Dodaj ofertę ręcznie" would be the next step.
7. **Admin e-mail addresses** in the e-mail printouts use the plus-address tags `bolek` and `lolek`; confirm the tag.
8. **Inspector offers for Lipowa 14** are now dated 10 May (asked by phone, uploaded by hand), not 17 May. They are not
   part of the AI cache; the contractor offers are byte-identical to before.
9. **S3's rozdzielnik XLSX** should be produced by the app's own export during the seed, not mocked. *Done.*
10. `demo/rehearse.py` still expects the old preset names and 26 steps; update it when the engine switches over.
    *Done: it checks these cases.*
