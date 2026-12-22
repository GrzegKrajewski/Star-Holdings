# Demo playbook: one happy path (about 8½ minutes)

**The story is Bolek's working day.** He opens Start, collects contractor offers for Lipowa 14 and gets the board's choice. Then he settles the Grabowa 27 invoices: Lolek approves the split and it goes to accounting. He looks up the chosen contractor's phone in Dane. Finally he shows that the same app runs other processes.

Everything below runs on prepopulated data. The only typing is one short word in part 4.

**Nothing on this path depends on Gmail or the live AI.** The reset switches on two demo modes:
- **Tryb AI: Tylko pamięć.** AI buttons replay stored answers.
- **Poczta: Skrzynka demo (bez sieci).** Wyślij is recorded in the app, and Sprawdź skrzynkę receives the three demo offers.

Historia labels both honestly.

App: https://star-holdings.onrender.com · Bolek: `bolek` / `123` · Lolek: `lolek` / `123`

---

## 15 minutes before the call

1. Open the app in the browser window you will share. Set zoom to 100 % and maximise the window. If the page is slow, the free server is waking up; this can take up to a minute. Wait, and don't click again.
2. Log in as **bolek / 123**.
3. Click **Demo ▴** (bottom right) → **6 Resetuj demo** → **Tak, resetuj**. Wait about 20 s for *"Demo zresetowane: 7 projektów, 406 lokali."* Don't click anything else in the Demo menu.
4. Click **Opcje**. Check three settings:
   - Data demo **17/05/2027**;
   - Tryb AI **Tylko pamięć**;
   - Poczta **Skrzynka demo (bez sieci)**.
5. Click **Projekty**. You should see 7 cards. Lipowa 14 is under **Zablokowane**, and Lipowa 16 is the only card under **Nie rozpoczęte**.
6. Press **Ctrl+Shift+N** to open an InPrivate window. Open the app there and log in as **lolek / 123**. Maximise it and leave it on Start, which shows *"Nic nie czeka."*
7. Press **Alt+Tab** back to Bolek's window and click **Start**. The four tiles read **3 · 2 · 2 · 1**.
8. Two minutes before you share, click **Start** again; this keeps the server awake. Share your **entire screen**, so the switch to Lolek's window is visible.

If step 4, 5 or 7 looks different, repeat step 3. **Don't rehearse after the reset:** every click changes data. If you did click through, repeat steps 3–7.

**One habit for the whole demo:** after a button click, the page reloads at the top with a message saying what happened. Scroll down to the next button.

---

## Part 1: Start (about 1 minute)

![Start](demo/1_start.png)

1. **Point at the four tiles:** 3 Projekty w toku · 2 Zablokowane · 2 Kroki po terminie · 1 Do zatwierdzenia.
   *"This is the first screen Bolek opens in the morning: three projects running, two blocked, two steps late, one thing waiting for his approval. Nobody types these numbers; they come from the projects."*
2. **Point at Moje zadania:** two orange **Po terminie** rows, then row 4, *6.1 Rozlicz faktury · WM Grabowa 27*.
   *"His own tasks, nearest due date first. Two are late. Row four is the Grabowa 27 invoice settlement. The invoices are in, and we'll come back to it."*
3. **Point at Do zatwierdzenia:** one **Szkic AI** reminder.
   *"An AI-drafted reminder to owners. Nothing goes out until a person approves it."*
4. **Click row 2 of Moje zadania, "1.2 Zbierz oferty – wykonawca"** (WM Lipowa 14). The project opens with an orange **Zablokowane** chip and the line **brak ruchu 6 dni**.
   *"Nothing has moved here for six days, so the app blocked the project by itself. A project can't stall quietly. Let's collect the offers."*

---

## Part 2: Projekty (about 5 minutes)

### Lipowa 14: from inquiry to the board's choice

5. Leave the five ticked firms as they are. Click **Przygotuj szkic**. A box **"Szkic AI · z pamięci"** appears with an inquiry to five firms, listing 15 flats and 72,75 m².
   *"The AI wrote the inquiry from the project's own data. It stays a draft until Bolek sends it."*
6. Scroll down and click **Wyślij**. The top reads *"Wysłano (5): …"*, and the chip turns blue: **W toku**.
   *"Five e-mails in one click, and the project unblocked itself because something happened."*

   ![Sent](demo/2a_wyslano.png)
7. Scroll down to **Odpowiedzi – oferty** and click **Sprawdź skrzynkę**. You see *"Nowe wiadomości: 3"* and three offer cards with PDFs.
   *"Three firms replied with PDF offers. For the demo the mailbox is simulated; in daily use this reads the inbox."*
8. Scroll down and click **Analizuj** (next to Sprawdź skrzynkę). Each card gets a **Propozycja** line and the price: Murex 690, Fasadex 615, Płyta-Serwis 745 zł/m².
   *"The AI read each e-mail and PDF, proposed where it belongs and pulled out the numbers. It assigns nothing on its own."*

   ![Proposals](demo/2b_propozycje.png)
9. Click the black **Przypisz** on the first card. The page jumps to the top, so scroll down and click **Przypisz** again. Do it a third time. Click **Przypisz** only, never Popraw or Ignoruj. After the third click the **Porównanie ofert** table appears.
   *"Each click files the e-mail and its PDF on this step and links it to the firm in our register."*
10. Don't click; point at the table. Fasadex is **najtańsza za m²**, and the **Pion 4** row is bold, showing **32,45 (+1,20)**.
    *"The comparison builds itself. Fasadex is cheapest, but it priced 1.2 m² more on riser 4 than our records. The app flags that before anyone signs."*

    ![Comparison](demo/2c_porownanie.png)
11. In the step list on the left, click **1.3 Prześlij porównanie ofert zarządowi**, then **Przygotuj szkic**. A draft to the three board members appears.
    *"The AI turns the comparison into an e-mail to the board, riser 4 included."*
12. Scroll down and click **Wyślij**. You see *"Wysłano (3): …"*.
    *"Sent, and kept on the step, so nobody digs through mailboxes later."*
13. On the left, click **1.4 Zarząd wybiera wykonawcę**. Select the round button next to **Fasadex s.c.** and click **Zapisz**. Leave Data decyzji empty, and don't click Zakończ.
    *"The board picked Fasadex. Bolek records it under his name."*

### Grabowa 27: invoice settlement and hand-over to accounting

14. Click **Projekty**. Point at Lipowa 14, now under **W toku**. Then click the **Grabowa 27** card; it opens on **6.1 Rozlicz faktury**.
    *"Now a project at the other end. Grabowa 27 is built and the invoices are in."*
15. Don't click; point at **Faktury**: two invoices from KSeF, both **zgodna** with their contracts. Under them, **Rozdzielnik** shows 50 % · 62,25 m² · 14 lokali.
    *"Both invoices came from KSeF and were matched to their contracts. The owners pay half of the contractor's invoice, split by balcony area."*
16. Click **Oblicz**. You see *"Obliczono rozdzielnik … 21 990,11 zł"*, a table of 14 flats, and under **Wyjątki**: *Lokal 8: przyjęto 4,70 m², w umowie 5,10 m²*.
    *"One click splits 21 990 zł across 14 flats. Flat 8 was accepted at 4.70 m², so it pays for 4.70, and the approver sees that exception."*

    ![Split](demo/2d_rozdzielnik.png)
17. Scroll down and click **Zatwierdź**. Not **Zakończ**, the black button just below it. The top reads *"Zatwierdzić musi inna osoba niż ta, która liczyła."*
    *"Bolek can't approve his own numbers. The four-eyes rule is in the app, not in a procedure document."*
18. Press **Alt+Tab** to Lolek's window and click **Start**. Under **Do zatwierdzenia**: *Rozdzielnik · R/PRJ-GRA-2027-01/1 · policzył(a) Bolek Mazur*. This can take up to 3 s, so don't click twice.
    *"This is Lolek, the second manager. The split is already in his queue."*

    ![Lolek's Start](demo/2e_start_lolek.png)
19. Click that **Rozdzielnik** link. Grabowa 27, step 6.1 opens.
20. Scroll down and click **Zatwierdź** (again, not Zakończ). You see *"Zatwierdzono rozdzielnik …"*, and the table now says *Zatwierdził: Lolek Kowal*.
    *"Lolek checks the exception and approves."*
21. Scroll down and click **Przekaż do księgowości** once; it's the button to the right of **Pobierz XLSX**. The top message names the accounting office and three files. A grey box appears: **Przekazano do księgowości: 17.05.2027**, with Biuro Rachunkowe Saldo Sp. z o.o., the XLSX and both invoices.
    *"One click sends accounting the approved split as a spreadsheet, together with both invoices."*
22. Don't click; point at **Historia** (right column): *przekazany do księgowości · Lolek*, *zatwierdzony · Lolek*, *obliczony · Bolek*. Each line ends in **człowiek** or **AI**.
    *"Every step leaves a line: who, what, when, and whether a person or the AI did it. If accounting asks who approved this, the answer is here."*

    ![Hand-over and history](demo/2f_ksiegowosc.png)

---

## Part 3: Dane (about 45 seconds)

23. Press **Alt+Tab** back to Bolek's window and click **Dane**. You see the tiles (406 lokale · 4 wspólnoty · 7 budynki …) and one card per wspólnota.
    *"Dane is the register every project reads from: flats, owners and the firms we work with."*
24. Type **`Fasadex`** in the search box; don't press Enter. **Firmy 1** shows Fasadex s.c. with its phone.
    *"The board picked Fasadex, so I need to call them about the start date. I type the name, and there's the number."*
25. Wait a second, then click **Fasadex s.c.** A card opens with contact person **Ewa Ostrowska**, the phone, the e-mail and the NIP.
    *"One card has who to ask for and how to reach them. The same box finds any of the 406 owners by name, address or phone."*

    ![Fasadex card](demo/3_dane_fasadex.png)

---

## Part 4: Other processes (about 1 minute 45 seconds)

26. Click **Projekty** → **Nowy projekt**. Under **Start z** you see Remont · Remont z inspektorem · Uchwała właścicieli. Fill nothing in. Click **Projekty** to leave; nothing is saved.
    *"Every project starts from a template: one contractor, with an inspector, or an owners' vote. A new process is a new template file, not new code."*

    ![Templates](demo/4a_szablony.png)
27. Under **W toku**, click **Uchwała nr 3/2027 – WM Jaśminowa 8**. It opens on **3.1 Zbierz głosy**: its own four stages, the same step card, and **49,24 % za · niepodjęta**.
    *"This isn't a renovation; it's an owners' vote, built from the same parts. 32 of 64 flats voted yes, but the vote counts ownership shares: 49.24 %, so it hasn't passed."*

    ![Owners' vote](demo/4b_uchwala.png)
28. Click **Projekty**, then the only card under **Nie rozpoczęte** (Lipowa 16). Steps 1.5–1.7 are tagged **Wykonawca B**.
    *"This building needs two contractors. 'Dodaj wykonawcę' added the second track in one click."*

    ![Second contractor](demo/4c_wykonawca_b.png)
29. Click **Edytuj kroki** (under the steps). On **1.7 Zarząd wybiera wykonawcę B**, click **Zmień**. Click in **Nazwa**, press **End**, type **` (balustrady)`** and press **Enter**. Scroll down to **Historia**. Then click **Zakończ edycję**.
    *"Small changes happen on the project. History records who changed what, with the old and new name."*

    ![Step history](demo/4d_historia.png)
30. **Close:** *"The same building blocks run a renovation with one contractor, with an inspector, or an owners' vote. Adding a contractor or changing a step is a click, and every change is logged."*

---

## Don't click

- **Demo ▴** during the demo, especially **Resetuj demo**: it erases what you did live.
- **Sprawdź skrzynkę** on Start.
- Anything in **Opcje**.
- The browser's **Back** button. Use the black bar or the step list.
- **Zakończ**, which sits right under **Zatwierdź** and **Zapisz**.
- **Popraw** and **Ignoruj** on offer cards.
- Unticking firms in step 1.2. The stored AI answer fits those five.
- On Grabowa 27, the **Dzielona** ticks, **Oblicz ponownie**, and **Przekaż do księgowości** a second time.
- **Zadzwoń** in Dane: Windows opens a dialog on the shared screen.
- **Usuń** in Edytuj kroki. It now asks for confirmation; answer **Anuluj**.

## If something goes wrong

| Where | What you see | Do this |
| --- | --- | --- |
| Any page | Error page or blank page (Render restarting) | Wait 30–60 s and press F5 |
| Any page | Login page | Log in again as bolek / 123 (or lolek / 123) |
| Step 4 | The wrong step opens | **Demo ▴ → 5 Otwórz projekt demo** opens Lipowa 14, step 1.2 |
| Step 5 | "AI niedostępne – użyj szablonu" | A template has filled the draft. Click **Wyślij** anyway: *"if the AI is down, the template takes over"* |
| Step 7 | "Nowe wiadomości: 0" with no cards | **Demo ▴ → 1 Wstrzyknij 3 oferty do skrzynki**, then **Sprawdź skrzynkę** again |
| Step 8 | A card has no Propozycja line | **Popraw** on that card → check it says Lipowa 14 · 1.2 → **Przypisz** |
| Step 18 | Lolek's box says "Nic nie czeka." | Press F5 once; if still empty, **Projekty → Grabowa 27** |
| Step 20 | "Zatwierdzić musi inna osoba…" | You are in Bolek's window. **Alt+Tab** |
| Step 24 | "Brak wyników" | Typo. Clear with **×** and type `fasa` |
| Step 29 | Enter does nothing | Scroll down and click the small **Zapisz** under the form |

## If someone asks

- **"Is the AI live?"** *"Here it replays stored answers for these exact inputs, so the demo is fast and repeatable; that's what 'z pamięci' means. Switched to 'Na żywo' in Opcje, it calls the model."*
- **"Does the e-mail really go out?"** *"With Poczta set to Gmail it sends for real, and only to allowed addresses. Today it's the demo mailbox, and Historia says so."*
- **"What does accounting receive?"** Click the .xlsx link in the grey box, which downloads it, or open Grabowa 27 step **6.3 Zapłać faktury**, which shows the same hand-over box. The invoices are KSeF XML, which accounting software reads directly.
- **"Why does flat 8 pay less?"** *"Its balcony was accepted at 4.70 m², not the 5.10 in the contract. The split uses the accepted area, and the approver sees the exception."*

## Checked on 22 Dec 2026

The checks ran on the hosted app, on demo date 17 May 2027:
- **Part 2:** 3 full runs from a fresh reset, 30 of 30 checks each time. One extra run in a real browser, with real clicks.
- **Parts 1, 3 and 4:** checked separately, in parallel, each in the fresh state.
- **Timings:** every click answers in under 2 s; the whole of part 2 is about 25 s of waiting in total. The reset takes about 20 s, and logging in takes about 3 s.
- **Tests:** the full test suite (350) and the rehearsal script (33 checks) pass.
