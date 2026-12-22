"""The demo board of docs/DEMO_CASES.md (APP_SPEC 12, 14), seeded after the reset; demo clock 17 May 2027.

Seven projects, created in the order they were opened, from the real templates and blocks:
- S3  WM Sasanki 3, piony 1–3 (Remont, Lolek): Zakończone. Every step done; contract signed by email;
      the cost split computed by Lolek and approved by Bolek with the app's own code, its XLSX made by the
      app's export and attached to step 6.1.
- G27 WM Grabowa 27, piony 1–2 (Remont z inspektorem, Bolek): W toku. Stages 1–5 done, contracts and
      protocols signed in person; step 6.1 open with both KSeF invoices (beat 7).
- J8  WM Jaśminowa 8, piony 1–5 (Remont, Bolek): W toku, stage 4 (beat 6): readiness 9 / 3 / 2 / 1 and a
      plain reminder draft waiting; contract signed by email.
- S5  WM Sasanki 3, bud. B (Sasanki 5), piony 1–6 (Remont, Bolek): blocked by hand.
- UCH Uchwała nr 3/2027, WM Jaśminowa 8 (Uchwała właścicieli, Lolek): 39 of 64 votes, 49,24 % za.
- L14 WM Lipowa 14, piony 3–5 (Remont z inspektorem, Bolek): the hero. 1.1 done with the board's
      resolution, the inspector track (Lolek) done by hand; the contractor track waits for beats 3–5.
      Last event 11 May, so the board shows "brak ruchu 6 dni".
- L16 WM Lipowa 14, bud. B (Lipowa 16), piony 1–4 (Remont, Lolek): Nie rozpoczęte, with a second
      contractor track (Wykonawca B, Bolek) added by Dodaj wykonawcę.

The interim projects of the engine rework (Grabowa 29, Sasanki 3 piony 7–9, Lipowa 16 piony 5–8) are gone:
the plan is the source of truth and the full cases now cover what they showed.

Projects are made by the app's create_project / add_contractor; their history is written by
db.demo_writer.Story with the times of the story. Files come from demo/dokumenty as manifest.json lists
them (python -m demo.make_documents); figures from the synthetic register and the offers' documents, so
amounts, m², dates and names agree across steps, documents and events.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from typing import Any

from email.utils import make_msgid

from app import config, db, drafts, events, mail, money, projects
from app.bloki import koszt, oferty, rozliczenie
from db.demo_writer import Story, at, case_file, manifest
from demo import case_documents as cd
from demo.make_documents import _locative, _pl_date

Log = Callable[[str], None]
REASON = "Dane demo"
B, L = "bolek", "lolek"
NAMES = {B: cd.ADMINS[B][0], L: cd.ADMINS[L][0]}
PHONES = {B: cd.ADMINS[B][1], L: cd.ADMINS[L][1]}
RESIDENTS_TODO = ("opróżnienie balkonu z donic, mebli i rzeczy osobistych do {dzien};",
                  "demontaż anten, suszarek i osłon przymocowanych do balustrad;",
                  "zgłoszenie zabudów i szkleń balkonu – ustalimy sposób prowadzenia robót;",
                  "potwierdzenie gotowości balkonu w odpowiedzi na tę wiadomość albo telefonicznie.")


# ============================================================================== data from the documents

@lru_cache(maxsize=1)
def _crm() -> cd._Crm:
    return cd._Crm(config.plus_address)


def offer_doc(case: str, kontrahent_id: int) -> dict[str, Any]:
    """An offer of docs/DEMO_CASES.md exactly as its PDF in demo/dokumenty states it."""
    spec = next(s for s in cd.CASE_OFFERS if s["case"] == case and s["kontrahent_id"] == kontrahent_id)
    return cd._offer(_crm(), spec)


def offer_dane(doc: Mapping[str, Any]) -> dict[str, Any]:
    """The offer's fields as analiza_skrzynki stores them in app.oferta.dane (APP_SPEC 8.3)."""
    lines = [{"opis": ln["opis"], "jm": ln["jm"], "ilosc": str(ln["ilosc"]), "cena_jedn_netto": str(ln["cena_jedn_netto"]),
              "pion": None if ln["pion"] is None else str(ln["pion"]), "strona": 1} for ln in doc["positions"]]
    pages = ("firma", "nip", "data", "waznosc", "cena_m2_plyty", "razem_netto", "vat", "razem_brutto",
             "termin_realizacji", "gwarancja_lat", "uwagi")
    return {"firma": doc["company"], "nip": doc["nip"], "data": doc["date"].isoformat(),
            "waznosc": f"{doc['validity_days']} dni", "pozycje": lines, "cena_m2_plyty": str(doc["price_per_m2"]),
            "razem_netto": str(doc["net"]), "vat": str(doc["vat"]), "razem_brutto": str(doc["gross"]),
            "termin_realizacji": oferty.plural(doc["completion_weeks"], "tydzień", "tygodnie", "tygodni")
            + " od przekazania placu budowy",
            "gwarancja_lat": doc["warranty_years"], "uwagi": " ".join(doc["notes"]), "strony": dict.fromkeys(pages, 1)}


def umowa(numer: str) -> dict[str, Any]:
    return next(u for u in manifest()["umowy"] if u["numer"] == numer)


def kontrahent(kid: int) -> dict[str, Any]:
    found = db.row("SELECT id, typ, nazwa, nip, email, osoba_kontaktowa FROM crm.kontrahent WHERE id = %s", (kid,))
    assert found is not None
    return found


def zarzad(s: Story) -> list[str]:
    return [a for a, _ in drafts.zarzad_recipients(s.p["wspolnota_id"])]


def prezes(s: Story) -> str:
    r = db.row("SELECT imie, nazwisko, email FROM crm.v_zarzad WHERE wspolnota_id = %s AND funkcja = 'prezes zarządu'",
               (s.p["wspolnota_id"],))
    assert r is not None
    return f"{r['imie']} {r['nazwisko']} <{r['email']}>"


def owner_emails(s: Story, numery: list[int] | None = None) -> list[str]:
    """Owners' addresses of the project's lokale (or of the given lokale), once each, as the email block sends."""
    rows = [lok for n, lok in sorted(s.lokale.items()) if numery is None or n in numery]
    return email_addresses(rows)


def email_addresses(rows: list[dict[str, Any]]) -> list[str]:
    seen: dict[str, str] = {}
    for r in rows:
        e = (r["email"] or "").strip()
        if e and e.lower() not in seen:
            seen[e.lower()] = e
    return list(seen.values())


# ============================================================================== texts (plain, formal Polish)

def street(s: Story) -> tuple[str, str]:
    ulica, _, numer = str(s.p["budynek"]).rpartition(" ")
    return ulica, numer


def przy(s: Story) -> str:
    ulica, numer = street(s)
    return f"ul. {_locative(ulica)} {numer}"


def wspolnoty(s: Story) -> str:
    return str(s.p["wspolnota"]).replace("Wspólnota Mieszkaniowa", "Wspólnoty Mieszkaniowej")


def piony(s: Story) -> str:
    return projects.piony_text(koszt.piony_of(s.p))


def pl(d: date) -> str:
    return _pl_date(d)


def day_month(d: date) -> str:
    return pl(d).rsplit(" ", 2)[0]


def zl(x: Decimal | str) -> str:
    return koszt.text_pl(Decimal(str(x)))


def m2(x: Decimal | str) -> str:
    return koszt.fmt(Decimal(str(x))).replace("\u00a0", " ")


def signed(text: str, login: str) -> str:
    return f"{text}\n\nZ poważaniem\n{NAMES[login]}"


def inquiry(s: Story, *, termin: date, okres: str, railings: bool, login: str) -> tuple[str, str]:
    """zapytanie_ofertowe as sent: scope from the register, the positions to price, dates."""
    scope = oferty.scope_summary(oferty.register_lokale(s.pid))
    ulica, numer = street(s)
    lines = [f"- pion {d['pion']}: {d['liczba_lokali']} lokali, {m2(d['m2'])} m²" for d in scope["piony_szczegoly"]]
    items = ["- remont płyty balkonowej (skucie warstw, naprawa, hydroizolacja, nowa posadzka) – cena za 1 m², "
             "ilości osobno dla każdego pionu;"]
    if railings:
        items += ["- wymiana balustrady stalowej ocynkowanej – cena za sztukę (jedna na balkon);",
                  "- obróbki blacharskie krawędzi płyty – cena za mb (3 mb na balkon)."]
    body = "\n".join([
        "Szanowni Państwo,", "",
        f"w imieniu {wspolnoty(s)} zapraszamy do złożenia oferty na remont płyt balkonowych w budynku przy "
        f"{przy(s)} w Warszawie, {piony(s)}.", "",
        f"Zakres według ewidencji: {scope['liczba_lokali']} lokali z balkonami, łącznie {m2(scope['m2_razem'])} m² płyt.",
        *lines, "",
        "Prosimy o wycenę pozycji:", *items, "",
        "W ofercie prosimy podać także termin realizacji, okres gwarancji i ważność oferty.",
        f"Planowany termin robót: {okres}.",
        f"Oferty prosimy przesłać w odpowiedzi na tę wiadomość do {pl(termin)}"])
    return f"Zapytanie ofertowe – remont balkonów, {ulica} {numer}, {piony(s)}", signed(body, login)


def offer_mail(s: Story, doc: Mapping[str, Any], k: Mapping[str, Any], asked: date) -> tuple[str, str]:
    ulica, numer = street(s)
    body = "\n".join(["Dzień dobry,", "",
                      f"w odpowiedzi na zapytanie ofertowe z {pl(asked)} przesyłamy ofertę nr {doc['number']} na remont "
                      f"płyt balkonowych przy {przy(s)}. Oferta jest ważna {doc['validity_days']} dni.", "",
                      "Z poważaniem", str(k["osoba_kontaktowa"]), str(k["nazwa"])])
    return f"Re: Zapytanie ofertowe – remont balkonów, {ulica} {numer}, {piony(s)}", body


def summary(s: Story, offers: list[dict[str, Any]], ai_part: dict[str, Any], login: str) -> tuple[str, str]:
    """podsumowanie_ofert as sent: the code's comparison table plus the AI's short summary."""
    cmp = oferty.compare_offers(offers, money.area_by_pion(oferty.register_lokale(s.pid)))
    text = oferty.summary_email(s.p["nazwa"], "Wykonawca", oferty.comparison_text(cmp), ai_part)
    return f"Porównanie ofert – {s.p['nazwa']}", drafts.fill(text, {"podpis": NAMES[login]})


def cover_letter(s: Story, u: Mapping[str, Any], k: Mapping[str, Any], *, termin: tuple[date, date], uwagi_do: date,
                 login: str, cena_m2: Decimal | None = None) -> tuple[str, str]:
    """pismo_umowa: the key terms of the contract for the board (the clauses are in the contract itself)."""
    netto, stawka = Decimal(u["wartosc_netto"]), Decimal(u["stawka_vat"])
    brutto = Decimal(u["brutto"])
    scope = oferty.scope_summary(oferty.register_lokale(s.pid))
    terms = [f"- wynagrodzenie: {zl(netto)} netto, VAT {koszt.fmt_proc(stawka)}%, razem {zl(brutto)} brutto;"]
    if cena_m2 is not None:
        terms += [f"- cena za 1 m² płyty: {zl(cena_m2)} netto; rozliczenie według m² przyjętych w protokole odbioru;",
                  f"- termin robót: {day_month(termin[0])} – {pl(termin[1])};",
                  "- gwarancja: 5 lat od odbioru końcowego;",
                  "- kara umowna za zwłokę: 0,1% wynagrodzenia netto za każdy dzień."]
        what = (f"projekt umowy nr {u['numer']} z {k['nazwa']} na remont płyt balkonowych, {piony(s)} "
                f"({scope['liczba_lokali']} balkonów, {m2(scope['m2_razem'])} m²)")
        att = "W załączniku zestawienie lokali i m² (załącznik nr 1 do umowy)."
    else:
        terms += [f"- nadzór od przekazania placu budowy ({pl(termin[0])}) do odbioru końcowego;",
                  "- kontrola robót co najmniej raz w tygodniu oraz przy robotach zanikających."]
        what = f"projekt umowy nr {u['numer']} z {k['nazwa']} na nadzór inwestorski przy remoncie balkonów, {piony(s)}"
        att = ""
    body = "\n".join(["Szanowni Państwo,", "", f"przesyłamy {what}.", "", "Najważniejsze warunki:", *terms, "",
                      *([att, ""] if att else []), f"Prosimy o uwagi do projektu do {pl(uwagi_do)}"])
    kind = "z wykonawcą" if cena_m2 is not None else "z inspektorem nadzoru"
    ulica, numer = street(s)
    return f"Projekt umowy {kind} – remont balkonów, {ulica} {numer}", signed(body, login)


def to_sign(s: Story, u: Mapping[str, Any], k: Mapping[str, Any], termin: tuple[date, date], login: str) -> tuple[str, str]:
    body = "\n".join(["Szanowni Państwo,", "",
                      f"przesyłamy do podpisu umowę nr {u['numer']} na remont balkonów w budynku przy {przy(s)}, "
                      f"{piony(s)}: {k['nazwa']}, {zl(u['wartosc_netto'])} netto, VAT {u['stawka_vat']}%, razem "
                      f"{zl(u['brutto'])} brutto; termin robót {day_month(termin[0])} – {pl(termin[1])} "
                      "Załącznik nr 1 zawiera zestawienie lokali i m².", "",
                      "Prosimy o podpisanie umowy i odesłanie skanu podpisanego egzemplarza w odpowiedzi na tę wiadomość."])
    return f"Umowa {u['numer']} do podpisu – remont balkonów, {street(s)[0]} {street(s)[1]}", signed(body, login)


def notice(s: Story, firma: str, start: date, koniec: date, kolejnosc: str, login: str) -> tuple[str, str, dict[str, str]]:
    """ogloszenie as sent: the email, the stairwell text (its PDF) and the app text."""
    ulica, numer = street(s)
    przed = pl(start - timedelta(days=1))
    p_nr = piony(s).removeprefix("piony ").removeprefix("pion ")
    email = "\n".join(["Szanowni Państwo,", "",
                       f"informujemy, że w dniach {day_month(start)} – {pl(koniec)} firma {firma} przeprowadzi remont płyt "
                       f"balkonowych w pionach {p_nr} budynku przy {przy(s)} ({kolejnosc}).", "",
                       "Prosimy o:", *[f"- {t.format(dzien=przed)}" for t in RESIDENTS_TODO], "",
                       "W czasie robót prosimy nie przebywać na balkonach. Roboty trwają w dni robocze w godzinach 8:00–17:00.",
                       "", f"Kontakt: administrator {NAMES[login]}, tel. {PHONES[login]}."])
    klatka = "\n".join(["OGŁOSZENIE", "",
                        f"Remont balkonów: {day_month(start)} – {pl(koniec)}, piony {p_nr} ({kolejnosc}). "
                        f"Wykonawca: {firma}.", "",
                        f"Do {przed} prosimy opróżnić balkony, zdjąć anteny i suszarki z balustrad oraz zgłosić zabudowy "
                        "i szklenia.", "",
                        f"Gotowość balkonu prosimy potwierdzić u administratora: {NAMES[login]}, tel. {PHONES[login]}.", "",
                        f"Zarząd {wspolnoty(s)}"])
    app = (f"Remont balkonów {start:%d.%m} – {koniec:%d.%m.%Y}, piony {p_nr}: opróżnij balkon do "
           f"{start - timedelta(days=1):%d.%m} i potwierdź gotowość.")
    return (f"Remont balkonów od {pl(start)} – ul. {ulica} {numer}, {piony(s)}", signed(email, login),
            {"tekst_klatka": klatka, "tekst_aplikacja": app})


# ============================================================================== shared steps

def offers_round(s: Story, case: str, asked: datetime, termin: date, okres: str, railings: bool, login: str,
                 answers: list[tuple[int, str]], also_asked: list[int] = ()) -> dict[int, dict[str, Any]]:
    """Step 1.2: the AI inquiry sent to the companies, then each offer from the inbox assigned to the step.
    answers: (kontrahent id, "HH:MM" on the offer's own date). Returns the stored offers by company."""
    firms = [k for k, _ in answers] + list(also_asked)
    temat, tresc = inquiry(s, termin=termin, okres=okres, railings=railings, login=login)
    s.sent("1.2", login, asked - timedelta(minutes=10), asked, oferty.ZAPYTANIE, temat, tresc,
           [kontrahent(k)["email"] for k in firms], ai_draft=True, edited=True, extra={"kontrahenci": firms})
    stored: dict[int, dict[str, Any]] = {}
    for kid, hm in answers:
        doc, k = offer_doc(case, kid), kontrahent(kid)
        dane = offer_dane(doc)
        subject, body = offer_mail(s, doc, k, asked.date())
        received = at(doc["date"], hm)
        oid = s.offer("1.2", login, received, received + timedelta(minutes=10), k, dane, doc["file"], subject, body,
                      triage=f"Oferta na remont płyt balkonowych przy {przy(s)} w odpowiedzi na zapytanie ofertowe.")
        stored[kid] = {"id": oid, "firma": k["nazwa"], "plik_id": None, "wybrana": False, "dane": dane,
                       "waznosc_dni": doc["validity_days"], "termin_tyg": doc["completion_weeks"],
                       "gwarancja_lat": doc["warranty_years"]}
    return stored


def board_choice(s: Story, case: str, login: str, offer_id: int, decided: date) -> None:
    """Step 1.4: the board's email, the chosen offer, done."""
    e = case_file(f"email_zarzad_wybor_{cd.CASES[case]['tag']}.pdf", case, "1.4")
    when = datetime.fromisoformat(e["dodano"])
    s.doc("1.4", e["plik"], case)
    s.fields("1.4", login, when + timedelta(minutes=1), oferta=offer_id, data_decyzji=decided.isoformat())
    s.finish("1.4", login, when + timedelta(minutes=5))


def contract_by_email(s: Story, case: str, login: str, numer: str, sent: datetime, termin: tuple[date, date]) -> None:
    """Step 3.1 signed by email: the contract sent to the board and the contractor, each signed copy back."""
    u = umowa(numer)
    k = kontrahent(u["kontrahent_id"])
    temat, tresc = to_sign(s, u, k, termin, login)
    s.sent("3.1", login, sent - timedelta(minutes=10), sent, "pismo_umowa", temat, tresc, zarzad(s) + [k["email"]],
           ai_draft=True)
    slug = numer.replace("/", "-")
    for party in ("wykonawca", "zarzad"):
        e = case_file(f"umowa_{slug}_podpis_{party}.pdf", case, "3.1")
        received = datetime.fromisoformat(e["podpis"]["otrzymano"])
        if party == "wykonawca":
            sender, klucz, strona = f"{k['nazwa']} <{k['email']}>", f"k{k['id']}", str(k["nazwa"])
            body = f"Dzień dobry,\n\nw załączniku podpisany egzemplarz umowy {numer}.\n\nZ poważaniem\n{k['osoba_kontaktowa']}"
        else:
            sender, klucz = prezes(s), "zarzad"
            strona = f"Zarząd {drafts.short_wspolnota(s.p['wspolnota'])}"
            body = (f"Dzień dobry,\n\nw załączniku umowa {numer} podpisana przez Zarząd.\n\n"
                    f"Pozdrawiam\n{sender.split(' <')[0]}")
        s.signed_by_email("3.1", login, received, received + timedelta(minutes=5), klucz, strona, sender,
                          f"Re: {temat}", body, e["plik"])
        last = received + timedelta(minutes=5)
    s.finish("3.1", login, last + timedelta(minutes=2))


def in_person(s: Story, case: str, nr: str, name: str, login: str) -> None:
    e = case_file(name, case, nr)
    when = datetime.fromisoformat(e["dodano"])
    s.signed_in_person(nr, login, when, name, date.fromisoformat(e["podpis"]["data"]), e["podpis"]["miejsce"])
    s.finish(nr, login, when + timedelta(minutes=5))


def resolution(s: Story, case: str, login: str, nr_uchwaly: str, kiedy: date, budzet: str) -> datetime:
    """Step 1.1: the board's resolution attached and its figures typed in. Returns when the step can close."""
    e = case_file(f"uchwala_zarzadu_{nr_uchwaly.replace('/', '-')}_{cd.CASES[case]['tag']}.pdf", case, "1.1")
    added = datetime.fromisoformat(e["dodano"])
    s.doc("1.1", e["plik"], case)
    s.fields("1.1", login, added + timedelta(minutes=5), uchwala_nr=nr_uchwaly, uchwala_data=kiedy.isoformat(),
             udzial_wlascicieli="50", budzet_netto=budzet)
    return added + timedelta(minutes=10)


# ============================================================================== the cases

def s3(s: Story) -> int:
    """WM Sasanki 3, piony 1–3: finished. Returns the id of step 6.1 (the split is computed after this)."""
    s.finish("1.1", L, resolution(s, "S3", L, "3/2026", date(2026, 4, 8), "75000.00"))
    offers = offers_round(s, "S3", at(date(2026, 4, 22), "10:15"), date(2026, 5, 7), "wrzesień–październik 2026 r.",
                          True, L, [(5, "09:30"), (1, "09:30")], also_asked=[2])
    s.comment("1.2", L, at(date(2026, 5, 8), "09:00"), "Fasadex nie odpowiedział.")
    s.finish("1.2", L, at(date(2026, 5, 8), "09:05"))
    temat, tresc = summary(s, list(offers.values()), {
        "podsumowanie": "Wpłynęły dwie oferty na remont balkonów w pionach 1–3 (12 balkonów, 60,80 m² płyt według "
                        "ewidencji); Fasadex s.c. nie odpowiedział na zapytanie. Tańsza jest oferta Renowa Budownictwo "
                        "Sp. j.: 670,00 zł netto za 1 m² płyty, razem 61 088,00 zł netto, o 2 448,00 zł mniej niż "
                        "Murex Remonty Sp. z o.o.",
        "najtansza_cena_m2": {"firma": "Renowa Budownictwo Sp. j.", "cena_m2": "670.00"},
        "roznice_zakresu": ["Obie oferty obejmują płyty, balustrady i obróbki blacharskie; Renowa wlicza rusztowania "
                            "w ceny jednostkowe."],
        "braki": [], "ryzyka": []}, L)
    s.sent("1.3", L, at(date(2026, 5, 8), "09:20"), at(date(2026, 5, 8), "09:35"), oferty.PODSUMOWANIE, temat, tresc,
           zarzad(s), ai_draft=True, extra={"oferty": [o["id"] for o in offers.values()]})
    s.finish("1.3", L, at(date(2026, 5, 8), "09:40"))
    board_choice(s, "S3", L, offers[5]["id"], date(2026, 5, 20))

    s.confirm_scope("2.1", L, at(date(2026, 6, 2), "10:00"))
    s.finish("2.1", L, at(date(2026, 6, 2), "10:05"))
    s.skip("2.2", L, at(date(2026, 6, 2), "10:10"), "Metraże z oferty zgodne z rejestrem")
    u = umowa("UM/SAS/2026/04")
    s.doc("2.3", "projekt_umowy_UM-SAS-2026-04.pdf", "S3")
    s.fields("2.3", L, at(date(2026, 6, 16), "12:02"), umowa_nr=u["numer"], wartosc_netto=u["wartosc_netto"])
    s.project(L, at(date(2026, 6, 16), "12:03"), koniec_plan=date(2026, 10, 16))
    s.contract("2.3", L, at(date(2026, 6, 16), "12:05"), u["numer"], u["kontrahent_id"], date.fromisoformat(u["data"]),
               Decimal(u["wartosc_netto"]), Decimal(u["stawka_vat"]))
    k5 = kontrahent(5)
    termin = (date(2026, 9, 1), date(2026, 10, 16))
    temat, tresc = cover_letter(s, u, k5, termin=termin, uwagi_do=date(2026, 6, 26), login=L, cena_m2=Decimal("670.00"))
    s.sent("2.3", L, at(date(2026, 6, 16), "12:05"), at(date(2026, 6, 16), "12:10"), "pismo_umowa", temat, tresc,
           zarzad(s), ai_draft=True)
    s.finish("2.3", L, at(date(2026, 6, 16), "12:15"))
    s.comment("2.4", L, at(date(2026, 6, 30), "11:00"), "Bez uwag zarządu.")
    s.finish("2.4", L, at(date(2026, 6, 30), "11:05"))
    contract_by_email(s, "S3", L, u["numer"], at(date(2026, 7, 6), "10:00"), termin)

    s.fields("4.1", L, at(date(2026, 8, 10), "10:00"), data_startu="2026-09-01")
    temat, tresc, extra = notice(s, k5["nazwa"], *termin, "kolejno piony 1, 2 i 3", L)
    s.sent("4.1", L, at(date(2026, 8, 10), "10:05"), at(date(2026, 8, 10), "10:20"), "ogloszenie", temat, tresc,
           owner_emails(s), ai_draft=True, extra=extra)
    s.doc("4.1", "ogloszenie_sasanki3.pdf", "S3")
    s.finish("4.1", L, at(date(2026, 8, 10), "10:35"))
    ready = [(4, "11.08", "email"), (5, "11.08", "email"), (6, "12.08", "email"), (7, "13.08", "email"),
             (9, "14.08", "email"), (10, "17.08", "telefon"), (11, "18.08", "email"), (12, "19.08", "telefon"),
             (13, "20.08", "email"), (15, "21.08", "email"), (8, "26.08", "email"), (14, "27.08", "email")]
    for i, (n, d, kanal) in enumerate(ready):
        when = at(date(2026, int(d[3:]), int(d[:2])), f"{9 + i % 7}:{(i * 17) % 60:02d}")
        if n == 8:   # the T-7 reminder went the day before to the two lokale without an answer
            reminder_to = [8, 14]
            temat_r = "Przypomnienie – gotowość balkonu do remontu od 1 września"
            tresc_r = signed("\n".join([
                "Szanowni Państwo,", "",
                "przypominamy, że 1 września 2026 r. rozpoczyna się remont balkonów w pionach 1–3 budynku przy "
                f"{przy(s)}. Ogłoszenie wysłaliśmy 10 sierpnia; nie otrzymaliśmy jeszcze potwierdzenia gotowości "
                "Państwa balkonu.", "",
                "Prosimy o opróżnienie balkonu i zdjęcie anten z balustrad do 31 sierpnia 2026 r. oraz o potwierdzenie "
                f"gotowości w odpowiedzi na tę wiadomość albo telefonicznie ({NAMES[L]}, tel. {PHONES[L]})."]), L)
            s.sent("4.3", L, at(date(2026, 8, 25), "09:00"), at(date(2026, 8, 25), "09:10"), "przypomnienie", temat_r,
                   tresc_r, owner_emails(s, reminder_to), ai_draft=True, extra={"lokale": reminder_to})
            s.finish("4.3", L, at(date(2026, 8, 25), "09:15"))
        s.readiness("4.2", L, when, n, "gotowy", kanal)
    s.finish("4.2", L, at(date(2026, 8, 28), "09:00"))
    s.skip("4.4", L, at(date(2026, 8, 28), "09:05"), "Brak przeszkód")
    in_person(s, "S3", "4.5", "protokol_otwarcia_sasanki3.pdf", L)

    s.fields("5.1", L, at(date(2026, 9, 1), "12:40"), rozpoczecie="2026-09-01")
    s.comment("5.1", L, at(date(2026, 10, 9), "14:00"), "Pion 3 skończony tydzień przed terminem.")
    s.fields("5.1", L, at(date(2026, 10, 16), "15:00"), zakonczenie="2026-10-16")
    s.finish("5.1", L, at(date(2026, 10, 16), "15:05"))
    accepted = {r["numer_lokalu"]: Decimal(r["m2_przyjete"]) for r in manifest()["m2_przyjete"]["S3"]}
    s.accepted_m2("5.2", L, at(date(2026, 10, 20), "14:40"), accepted)
    in_person(s, "S3", "5.2", "protokol_odbioru_sasanki3.pdf", L)

    e = case_file("faktura_wykonawca5_sasanki3.xml", "S3", "6.1")
    loaded = datetime.fromisoformat(e["dodano"])
    s.invoice("6.1", L, loaded, e["plik"], shared=True, shared_at=loaded + timedelta(minutes=1))
    return s.kid("6.1")


def s3_settle(s: Story) -> None:
    """S3 after the split: the XLSX went to accounting with the invoice (hand_over_split, on 6.1), the note
    to the board, the payment."""
    s.finish("6.1", L, at(date(2026, 11, 4), "10:05"))
    r = s.conn.execute("SELECT cel, roznica_fundusz FROM app.rozdzielnik WHERE projekt_id = %s ORDER BY id DESC LIMIT 1",
                       (s.pid,)).fetchone()
    f = s.conn.execute(koszt.INVOICES_SQL.format(extra=""), (s.pid,)).fetchone()
    body = "\n".join([
        "Szanowni Państwo,", "", "informujemy o rozliczeniu remontu balkonów w pionach 1–3.", "",
        f"- Faktura nr {f['numer']} z {pl(f['data'])}, {f['firma']}: {zl(f['netto'])} netto, {zl(f['brutto'])} brutto – "
        f"zgodna z umową nr {f['kontrola']['umowa']}.",
        f"- Udział właścicieli (50%): {zl(r['cel'])}, rozdzielony na 12 lokali według m² przyjętych w protokole odbioru "
        f"z 20 października 2026 r.; różnica zaokrągleń ({zl(r['roznica_fundusz'])}) zostaje w funduszu remontowym.",
        "", "Rozdzielnik zatwierdzono 4 listopada 2026 r. i przekazano do księgowości razem z fakturą do zapłaty."])
    s.sent("6.2", L, at(date(2026, 11, 5), "09:00"), at(date(2026, 11, 5), "09:10"), "notatka_faktura",
           f"Rozliczenie remontu balkonów – ul. Sasanki 3, piony 1–3", signed(body, L), zarzad(s), ai_draft=True,
           extra={"faktura_id": f["id"]})
    s.finish("6.2", L, at(date(2026, 11, 5), "09:15"))
    s.fields("6.3", L, at(date(2026, 11, 6), "12:00"), data_zaplaty="2026-11-06")
    s.comment("6.3", L, at(date(2026, 11, 6), "12:01"), "Zapłacone przez księgowość.")
    s.finish("6.3", L, at(date(2026, 11, 6), "12:05"))


def g27(s: Story) -> None:
    """WM Grabowa 27, piony 1–2: stages 1–5 done, step 6.1 open with both invoices (beat 7)."""
    done = resolution(s, "G27", B, "11/2026", date(2026, 11, 12), "70000.00")
    s.comment("1.1", B, done - timedelta(minutes=3), "Uchwała zarządu podpisana na zebraniu 12.11.")
    s.finish("1.1", B, done)
    s.doc("1.5", "oferta_inspektor3_grabowa27.pdf", "G27")
    offers = offers_round(s, "G27", at(date(2026, 11, 20), "10:10"), date(2026, 12, 4), "marzec–kwiecień 2027 r.",
                          False, B, [(4, "09:30"), (5, "09:30"), (1, "09:30")])
    s.doc("1.5", "oferta_inspektor1_grabowa27.pdf", "G27")
    s.comment("1.2", B, at(date(2026, 12, 2), "10:00"), "Renowa liczy rusztowanie osobno (3 200 zł).")
    s.comment("1.5", B, at(date(2026, 12, 2), "10:05"), "Obie wyceny telefonicznie, potwierdzone e-mailem.")
    s.finish("1.5", B, at(date(2026, 12, 2), "10:10"))
    s.finish("1.2", B, at(date(2026, 12, 3), "09:00"))
    temat, tresc = summary(s, list(offers.values()), {
        "podsumowanie": "Wpłynęły trzy oferty na remont płyt balkonowych w pionach 1–2 (62,65 m² według ewidencji). "
                        "Najtańsza jest oferta BetonTech Sp. z o.o.: 650,00 zł netto za 1 m², razem 40 722,50 zł netto. "
                        "Wszystkie oferty przyjmują metraże zgodne z ewidencją i 5 lat gwarancji.",
        "najtansza_cena_m2": {"firma": "BetonTech Sp. z o.o.", "cena_m2": "650.00"},
        "roznice_zakresu": ["Renowa Budownictwo Sp. j. liczy rusztowanie osobno: 3 200,00 zł netto ryczałtem. "
                            "W ofertach BetonTech i Murex rusztowanie jest wliczone w cenę."],
        "braki": [],
        "ryzyka": ["BetonTech podaje najkrótszy termin (6 tygodni) – warto potwierdzić dostępność ekipy od połowy marca."]},
        B)
    s.sent("1.3", B, at(date(2026, 12, 4), "10:45"), at(date(2026, 12, 4), "11:00"), oferty.PODSUMOWANIE, temat, tresc,
           zarzad(s), ai_draft=True, extra={"oferty": [o["id"] for o in offers.values()]})
    s.finish("1.3", B, at(date(2026, 12, 4), "11:05"))
    e = case_file("email_zarzad_wybor_grabowa27.pdf", "G27", "1.4")
    decided = datetime.fromisoformat(e["dodano"])
    s.doc("1.4", e["plik"], "G27")
    s.fields("1.4", B, decided + timedelta(minutes=2), oferta=offers[4]["id"], data_decyzji="2026-12-10")
    s.comment("1.4", B, decided + timedelta(minutes=3), "Zarząd chce kary 0,1 % dziennie.")
    s.finish("1.4", B, decided + timedelta(minutes=5))
    s.doc("1.6", e["plik"], "G27")
    s.fields("1.6", B, decided + timedelta(minutes=7), inspektor="Kontrola Budowlana Piotr Gil",
             wynagrodzenie_netto="4200.00", data_decyzji="2026-12-10")
    s.finish("1.6", B, decided + timedelta(minutes=10))

    s.confirm_scope("2.1", B, at(date(2027, 1, 12), "10:00"))
    s.comment("2.1", B, at(date(2027, 1, 12), "10:02"), "Zakres zgodny z ofertą, bez balustrad.")
    s.finish("2.1", B, at(date(2027, 1, 12), "10:05"))
    s.skip("2.2", B, at(date(2027, 1, 12), "10:10"), "Metraże z oferty zgodne z rejestrem")
    termin = (date(2027, 3, 15), date(2027, 4, 30))
    for nr, numer, rola_at in (("2.3", "UM/GRA/2027/02", "14:00"), ("2.4", "UM/GRA/2027/03", "14:20")):
        u = umowa(numer)
        k = kontrahent(u["kontrahent_id"])
        start = at(date(2027, 1, 29), rola_at)
        s.doc(nr, f"projekt_umowy_{numer.replace('/', '-')}.pdf", "G27")
        s.fields(nr, B, start + timedelta(minutes=2), umowa_nr=numer, wartosc_netto=u["wartosc_netto"])
        if nr == "2.3":
            s.project(B, start + timedelta(minutes=3), koniec_plan=termin[1])
        s.contract(nr, B, start + timedelta(minutes=4), numer, k["id"], date.fromisoformat(u["data"]),
                   Decimal(u["wartosc_netto"]), Decimal(u["stawka_vat"]))
        inspector = nr == "2.4"
        temat, tresc = cover_letter(s, u, k, termin=termin, uwagi_do=date(2027, 2, 5), login=B,
                                    cena_m2=None if inspector else Decimal("650.00"))
        # the inspector was chosen by hand (no offer row), so the app offers a plain letter there, not AI
        s.sent(nr, B, start + timedelta(minutes=5), start + timedelta(minutes=10), "email" if inspector else "pismo_umowa",
               temat, tresc, zarzad(s), ai_draft=not inspector)
        s.finish(nr, B, start + timedelta(minutes=15))
    s.comment("2.5", B, at(date(2027, 2, 3), "10:00"),
              "Zarząd pytał o inspektora przy odbiorach zbrojenia – jest w § 4 umowy z inspektorem, bez zmian.")
    s.comment("2.5", B, at(date(2027, 2, 10), "09:30"), "Zarząd akceptuje obie umowy.")
    s.finish("2.5", B, at(date(2027, 2, 10), "09:35"))
    in_person(s, "G27", "3.1", "umowa_UM-GRA-2027-02_podpisana.pdf", B)
    in_person(s, "G27", "3.2", "umowa_UM-GRA-2027-03_podpisana.pdf", B)

    s.fields("4.1", B, at(date(2027, 2, 22), "11:45"), data_startu="2027-03-15")
    temat, tresc, extra = notice(s, kontrahent(4)["nazwa"], *termin, "najpierw pion 1, potem pion 2", B)
    s.sent("4.1", B, at(date(2027, 2, 22), "11:50"), at(date(2027, 2, 22), "12:00"), "ogloszenie", temat, tresc,
           owner_emails(s), ai_draft=True, extra=extra)
    s.doc("4.1", "ogloszenie_grabowa27.pdf", "G27")
    s.finish("4.1", B, at(date(2027, 2, 22), "12:15"))
    ready = [(3, "23.02 09:10", "email"), (4, "23.02 14:25", "email"), (5, "24.02 10:05", "email"),
             (6, "24.02 16:40", "email"), (7, "25.02 11:15", "email"), (8, "26.02 09:30", "email"),
             (11, "27.02 10:20", "email"), (9, "01.03 12:00", "telefon"), (12, "02.03 09:45", "email"),
             (13, "03.03 15:10", "email"), (14, "04.03 11:30", "telefon"), (15, "05.03 10:00", "telefon"),
             (16, "06.03 13:20", "email")]
    for n, when, kanal in ready:
        s.readiness("4.2", B, at(date(2027, int(when[3:5]), int(when[:2])), when[6:]), n, "gotowy", kanal)
        if n == 8:
            s.readiness("4.2", B, at(date(2027, 2, 26), "11:05"), 10, "przeszkoda", "email",
                        "Antena satelitarna na balustradzie – właściciel zdejmie przed startem.")
    s.skip("4.3", B, at(date(2027, 3, 8), "09:00"), "Wszyscy odpowiedzieli przed T-7")
    s.readiness("4.2", B, at(date(2027, 3, 10), "11:00"), 10, "gotowy", "telefon", "Antena zdjęta.")
    s.comment("4.4", B, at(date(2027, 3, 10), "11:05"),
              "Lok. 10 (Henryk Stępień): antena zdjęta, potwierdzone telefonicznie.")
    s.finish("4.4", B, at(date(2027, 3, 10), "11:10"))
    s.finish("4.2", B, at(date(2027, 3, 12), "09:00"))
    in_person(s, "G27", "4.5", "protokol_otwarcia_grabowa27.pdf", B)

    s.fields("5.1", B, at(date(2027, 3, 15), "13:10"), rozpoczecie="2027-03-15")
    s.comment("5.1", B, at(date(2027, 4, 2), "14:00"), "Inspektor odebrał zbrojenie pionu 1.")
    s.comment("5.1", B, at(date(2027, 4, 19), "12:30"), "Pion 2: ubytek płyty przy lok. 8.")
    s.fields("5.1", B, at(date(2027, 4, 26), "16:00"), zakonczenie="2027-04-26")
    s.finish("5.1", B, at(date(2027, 4, 26), "16:05"))
    accepted = {r["numer_lokalu"]: Decimal(r["m2_przyjete"]) for r in manifest()["m2_przyjete"]["G27"]}
    s.accepted_m2("5.2", B, at(date(2027, 4, 29), "14:50"), accepted)
    in_person(s, "G27", "5.2", "protokol_odbioru_grabowa27.pdf", B)

    s.due("6.1", date(2027, 5, 20), B, at(date(2027, 5, 14), "15:00"))
    s.invoice("6.1", B, at(date(2027, 5, 14), "15:05"), "faktura_wykonawca4_grabowa27.xml", shared=True,
              shared_at=at(date(2027, 5, 14), "15:08"))
    s.invoice("6.1", B, at(date(2027, 5, 14), "15:06"), "faktura_inspektor3_grabowa27.xml", shared=False,
              shared_at=at(date(2027, 5, 14), "15:06"))
    s.comment("6.1", B, at(date(2027, 5, 14), "15:12"), "Faktury zgodne z umowami.")


def j8(s: Story) -> None:
    """WM Jaśminowa 8, piony 1–5: stage 4 in progress (beat 6)."""
    s.finish("1.1", B, resolution(s, "J8", B, "2/2027", date(2027, 1, 26), "60000.00"))
    offers = offers_round(s, "J8", at(date(2027, 2, 5), "09:50"), date(2027, 2, 18), "czerwiec–lipiec 2027 r.", True,
                          B, [(2, "09:30"), (3, "09:30")])
    s.finish("1.2", B, at(date(2027, 2, 19), "10:00"))
    temat, tresc = summary(s, list(offers.values()), {
        "podsumowanie": "Wpłynęły dwie oferty na remont balkonów w pionach 1–5 (15 balkonów, 57,15 m² płyt według "
                        "ewidencji). Tańsza jest oferta Fasadex s.c.: 640,00 zł netto za 1 m² płyty, razem 61 476,00 zł "
                        "netto. Oferta Płyta-Serwis Sp. z o.o. jest droższa o 9 783,00 zł netto, ale daje 7 lat gwarancji.",
        "najtansza_cena_m2": {"firma": "Fasadex s.c.", "cena_m2": "640.00"},
        "roznice_zakresu": ["Fasadex prowadzi roboty z podnośnika koszowego, bez rusztowań.",
                            "Płyta-Serwis wlicza w cenę wywóz gruzu i sprzątanie po robotach."],
        "braki": ["Fasadex nie podaje, czy wywóz gruzu jest w cenie – do potwierdzenia przed umową."],
        "ryzyka": []}, B)
    s.sent("1.3", B, at(date(2027, 2, 19), "10:10"), at(date(2027, 2, 19), "10:25"), oferty.PODSUMOWANIE, temat, tresc,
           zarzad(s), ai_draft=True, extra={"oferty": [o["id"] for o in offers.values()]})
    s.finish("1.3", B, at(date(2027, 2, 19), "10:30"))
    board_choice(s, "J8", B, offers[2]["id"], date(2027, 2, 24))

    s.confirm_scope("2.1", B, at(date(2027, 3, 3), "10:00"))
    s.finish("2.1", B, at(date(2027, 3, 3), "10:05"))
    s.skip("2.2", B, at(date(2027, 3, 3), "10:10"), "Metraże z oferty zgodne z rejestrem")
    u = umowa("UM/JAS/2027/03")
    k2 = kontrahent(2)
    termin = (date(2027, 6, 7), date(2027, 7, 16))
    s.doc("2.3", "projekt_umowy_UM-JAS-2027-03.pdf", "J8")
    s.fields("2.3", B, at(date(2027, 3, 17), "13:32"), umowa_nr=u["numer"], wartosc_netto=u["wartosc_netto"])
    s.project(B, at(date(2027, 3, 17), "13:33"), koniec_plan=termin[1])
    s.contract("2.3", B, at(date(2027, 3, 17), "13:35"), u["numer"], k2["id"], date.fromisoformat(u["data"]),
               Decimal(u["wartosc_netto"]), Decimal(u["stawka_vat"]))
    temat, tresc = cover_letter(s, u, k2, termin=termin, uwagi_do=date(2027, 3, 26), login=B, cena_m2=Decimal("640.00"))
    s.sent("2.3", B, at(date(2027, 3, 17), "13:35"), at(date(2027, 3, 17), "13:45"), "pismo_umowa", temat, tresc,
           zarzad(s), ai_draft=True)
    s.finish("2.3", B, at(date(2027, 3, 17), "13:50"))
    s.comment("2.4", B, at(date(2027, 3, 31), "10:00"), "Zarząd akceptuje bez zmian.")
    s.finish("2.4", B, at(date(2027, 3, 31), "10:05"))
    contract_by_email(s, "J8", B, u["numer"], at(date(2027, 4, 14), "10:00"), termin)

    plan = at(date(2027, 5, 10), "08:55")
    for i, (nr, due) in enumerate((("4.1", date(2027, 5, 17)), ("4.2", date(2027, 6, 4)), ("4.3", date(2027, 5, 31)),
                                   ("4.4", date(2027, 6, 4)), ("4.5", date(2027, 6, 7)))):
        s.due(nr, due, B, plan + timedelta(minutes=i))
    s.fields("4.1", B, at(date(2027, 5, 10), "09:00"), data_startu="2027-06-07")
    first = "\n".join([
        "Szanowni Państwo,", "",
        f"informujemy, że od 7 czerwca do 16 lipca 2027 r. firma {k2['nazwa']} przeprowadzi remont balkonów w pionach 1–5 "
        f"budynku przy {przy(s)}. Szczegółowe ogłoszenie wyślemy w przyszłym tygodniu; zawiśnie też na klatkach.", "",
        "Już teraz prosimy o potwierdzenie gotowości balkonu (bez zabudów, anten i rzeczy osobistych) w odpowiedzi na tę "
        f"wiadomość albo telefonicznie: {NAMES[B]}, tel. {PHONES[B]}."])
    s.sent("4.1", B, at(date(2027, 5, 10), "09:05"), at(date(2027, 5, 10), "09:15"), "email",
           "Remont balkonów od 7 czerwca 2027 r. – ul. Jaśminowa 8, piony 1–5", signed(first, B), owner_emails(s))
    answers = [(5, "11.05 08:40", "gotowy", "email", None), (7, "11.05 13:15", "gotowy", "email", None),
               (9, "12.05 09:05", "gotowy", "email", None),
               (6, "12.05 10:30", "przeszkoda", "email", "Zabudowa balkonu – właścicielka zdemontuje do 31.05."),
               (10, "12.05 17:20", "gotowy", "email", None), (12, "12.05 18:05", "gotowy", "email", None),
               (13, "13.05 09:50", "gotowy", "email", None),
               (11, "13.05 11:10", "przeszkoda", "email", "Antena satelitarna przykręcona do balustrady."),
               (15, "13.05 16:45", "gotowy", "osobiscie", "Potwierdził w biurze administracji."),
               (29, "14.05 08:30", "gotowy", "email", None),
               (16, "14.05 10:15", "odmowa", "email", "Nie zgadza się na termin w czerwcu; prosi o telefon."),
               (21, "15.05 10:40", "gotowy", "telefon", "Bez e-maila – potwierdziła telefonicznie.")]
    for n, when, status, kanal, opis in answers:
        s.readiness("4.2", B, at(date(2027, 5, int(when[:2])), when[6:]), n, status, kanal, opis)
    reminder = "\n".join([
        "Szanowni Państwo,", "",
        f"przypominamy, że 7 czerwca 2027 r. rozpoczyna się remont balkonów w pionach 1–5 budynku przy {przy(s)}. "
        "Nie otrzymaliśmy jeszcze potwierdzenia gotowości Państwa balkonu.", "",
        "Prosimy o usunięcie z balkonu donic, mebli i anten oraz o potwierdzenie gotowości do 4 czerwca 2027 r. – "
        f"w odpowiedzi na tę wiadomość albo telefonicznie ({NAMES[B]}, tel. {PHONES[B]}).", "",
        "Z poważaniem", "{podpis}"])
    s.draft("4.3", B, at(date(2027, 5, 15), "14:20"), "przypomnienie",
            "Przypomnienie – gotowość balkonu do remontu od 7 czerwca", reminder,
            extra={"lokale": [n for n, lok in sorted(s.lokale.items()) if lok["gotowosc"] == "nie sprawdzono"]})


def s5(s: Story) -> None:
    """WM Sasanki 3, bud. B (Sasanki 5): blocked by hand with the board's email."""
    s.project(B, at(date(2027, 4, 12), "10:01"),
              nazwa="Remont balkonów – WM Sasanki 3, bud. B (Sasanki 5), piony 1–6")
    s.due("1.1", date(2027, 4, 30), B, at(date(2027, 4, 12), "10:05"))
    s.fields("1.1", B, at(date(2027, 4, 20), "10:00"), udzial_wlascicieli="50", budzet_netto="48000.00")
    s.doc("1.1", "email_zarzad_wstrzymanie_sasanki5.pdf", "S5")
    s.comment("1.1", B, at(date(2027, 5, 3), "09:01"), "Czekamy na uchwałę właścicieli o finansowaniu.")
    reason, since = "Czekamy na uchwałę o finansowaniu z funduszu remontowego", at(date(2027, 5, 3), "09:02")
    s.actor(B)
    s.conn.execute("UPDATE app.projekt SET zablokowany = true, zablokowany_powod = %s, zablokowany_od = %s WHERE id = %s",
                   (reason, since, s.pid))
    s.event("projekt_zablokowany", B, since, powod=reason)


def uch(s: Story) -> None:
    """Uchwała nr 3/2027 of WM Jaśminowa 8: the second process; votes coming in (beat 8)."""
    u = cd.UCHWALA
    s.project(L, at(date(2027, 4, 28), "10:01"), nazwa="Uchwała nr 3/2027 – WM Jaśminowa 8, fundusz remontowy")
    s.doc("1.1", "projekt_uchwaly_3-2027_jasminowa8.pdf", "UCH")
    s.fields("1.1", L, at(date(2027, 4, 30), "11:05"), uchwala_nr=u["nr"], tytul=u["tytul"])
    s.finish("1.1", L, at(date(2027, 4, 30), "11:10"))
    body = "\n".join([
        "Szanowni Państwo,", "",
        f"przesyłamy do akceptacji projekt uchwały nr {u['nr']} w sprawie {u['tytul']}:", "",
        f"§ 1. Od {pl(u['od'])} zaliczka na fundusz remontowy wynosi {u['na']} zł miesięcznie za 1 m² powierzchni "
        f"użytkowej lokalu (dotychczas {u['z']} zł).",
        "§ 2. Zwiększone wpłaty przeznacza się na remont balkonów w pionach 6–16 budynku przy ul. Jaśminowej 8, "
        "planowany na lata 2028–2029, o szacunkowym koszcie 210 000 zł netto.",
        "§ 3. Wykonanie uchwały powierza się Zarządowi Wspólnoty.", "",
        f"Proponujemy głosowanie w trybie indywidualnego zbierania głosów do {pl(u['termin'])} Prosimy o akceptację "
        "treści albo uwagi."])
    s.sent("1.2", L, at(date(2027, 4, 30), "11:20"), at(date(2027, 4, 30), "11:30"), "email",
           f"Projekt uchwały nr {u['nr']} – fundusz remontowy, do akceptacji", signed(body, L), zarzad(s))
    s.doc("1.2", "email_zarzad_akceptacja_uchwaly_jasminowa8.pdf", "UCH")
    s.fields("1.2", L, at(date(2027, 5, 4), "19:42"), data_akceptacji="2027-05-04")
    s.finish("1.2", L, at(date(2027, 5, 4), "19:45"))

    s.fields("2.1", L, at(date(2027, 5, 5), "09:00"), termin_glosowania=u["termin"].isoformat())
    s.doc("2.1", "zawiadomienie_uchwala_3-2027_jasminowa8.pdf", "UCH")
    s.doc("2.1", "karta_glosowania_3-2027_jasminowa8.pdf", "UCH")
    body = "\n".join([
        "Szanowni Państwo,", "",
        f"Zarząd Wspólnoty Mieszkaniowej Jaśminowa 8 zaprasza do głosowania nad uchwałą nr {u['nr']} w sprawie "
        f"{u['tytul']} (z {u['z']} zł na {u['na']} zł za 1 m² miesięcznie, od {pl(u['od'])}). Zwiększone wpłaty "
        "sfinansują remont balkonów w pionach 6–16 w latach 2028–2029.", "",
        f"Głosy przyjmujemy do {pl(u['termin'])}:",
        "- kartą wrzuconą do skrzynki administracji na parterze,",
        "- skanem lub zdjęciem podpisanej karty wysłanym w odpowiedzi na tę wiadomość,",
        "- osobiście u członków Zarządu (lok. 3, 40 i 42).", "",
        "O wyniku głosowania zawiadomimy każdego właściciela.", "",
        f"Kontakt: administrator {NAMES[L]}, tel. {PHONES[L]}."])
    klatka = "\n".join([
        "OGŁOSZENIE", "",
        f"Głosowanie nad uchwałą nr {u['nr']} w sprawie {u['tytul']}: z {u['z']} zł na {u['na']} zł za 1 m² "
        f"miesięcznie, od {pl(u['od'])}", "",
        f"Głosy przyjmujemy do {pl(u['termin'])} – karty w skrzynce administracji na parterze albo u członków Zarządu "
        "(lok. 3, 40 i 42).", "", f"Kontakt: {NAMES[L]}, tel. {PHONES[L]}.", "",
        "Zarząd Wspólnoty Mieszkaniowej Jaśminowa 8"])
    s.sent("2.1", L, at(date(2027, 5, 5), "09:15"), at(date(2027, 5, 5), "09:20"), "email",
           f"Głosowanie nad uchwałą nr {u['nr']} – zaliczka na fundusz remontowy", signed(body, L), owner_emails(s),
           extra={"tekst_klatka": klatka})
    s.finish("2.1", L, at(date(2027, 5, 5), "09:30"))
    s.due("3.1", u["termin"], L, at(date(2027, 5, 5), "09:31"))   # votes close on the notice's deadline
    s.due("3.2", date(2027, 5, 18), L, at(date(2027, 5, 5), "09:32"))

    votes = [v for v in manifest()["uchwala_glosy"] if v["glos"]]
    cards_in = at(date(2027, 5, 14), "16:25")   # the board handed over the paper cards of owners without email
    timeline = []
    for v in votes:
        n, kiedy = v["numer_lokalu"], date.fromisoformat(v["data"])
        if n in cd.PAPER_CARDS:
            when = cards_in + timedelta(minutes=cd.PAPER_CARDS.index(n))
        else:
            when = at(kiedy, f"{9 + (n * 7) % 8}:{(n * 13) % 60:02d}")
        timeline.append((when, n, v["glos"], v["kanal"], kiedy))
    for when, n, glos, kanal, kiedy in sorted(timeline):
        s.vote("3.1", L, when, n, glos, kanal, kiedy)
        if when == cards_in + timedelta(minutes=len(cd.PAPER_CARDS) - 1):
            s.doc("3.1", "karty_glosowania_skan_jasminowa8.pdf", "UCH")


def l14(s: Story) -> None:
    """WM Lipowa 14, piony 3–5, the hero: 1.1 and the inspector track done; the contractor track waits."""
    plan = at(date(2027, 5, 10), "09:33")
    for nr in ("1.5", "1.6", "2.4", "3.2"):   # the inspector track is Lolek's
        s.owner(nr, L, B, plan)
    for i, (nr, due) in enumerate((("1.2", date(2027, 5, 14)), ("1.3", date(2027, 5, 21)), ("1.4", date(2027, 5, 28)),
                                   ("2.1", date(2027, 6, 4)))):
        s.due(nr, due, B, plan + timedelta(minutes=2 + i))
    resolution(s, "L14", B, "4/2027", date(2027, 5, 6), "85000.00")
    s.touch("1.5", L, at(date(2027, 5, 10), "11:00"))
    s.comment("1.5", L, at(date(2027, 5, 10), "11:05"),
              "Dzwoniłem do trzech inspektorów; Kontrola Budowlana Piotr Gil nie ma terminów do września.")
    s.file("1.5", L, at(date(2027, 5, 10), "12:10"), "oferta_inspektor1_lipowa14.pdf")
    s.file("1.5", L, at(date(2027, 5, 10), "15:45"), "oferta_inspektor2_lipowa14.pdf")
    s.comment("1.5", L, at(date(2027, 5, 10), "16:00"),
              "Nadzór Techniczny: wizyty co 10 dni. Inspekt-Bud: co tydzień i na wezwanie. Obie wyceny wysłane zarządowi.")
    s.finish("1.5", L, at(date(2027, 5, 10), "16:10"))
    s.comment("1.1", B, at(date(2027, 5, 11), "10:25"), "Zarząd potwierdził też e-mailem; budżet z planu gospodarczego 2027.")
    s.finish("1.1", B, at(date(2027, 5, 11), "10:30"))
    s.doc("1.6", "email_zarzad_wybor_inspektora_lipowa14.pdf", "L14")
    s.fields("1.6", L, at(date(2027, 5, 11), "15:27"), inspektor="Nadzór Techniczny Elżbieta Sowa",
             wynagrodzenie_netto="5800.00", data_decyzji="2027-05-11")
    s.comment("1.6", L, at(date(2027, 5, 11), "15:28"),
              "Zarząd chce inspektora przy każdym odbiorze zbrojenia – dopisać do umowy.")
    s.finish("1.6", L, at(date(2027, 5, 11), "15:30"))


def l16(s: Story) -> None:
    """WM Lipowa 14, bud. B (Lipowa 16): planned, nothing started; Wykonawca B is Bolek's."""
    plan = at(date(2027, 5, 14), "13:03")
    for nr, st in s.steps.items():
        if st["tor"] == "Wykonawca B":
            s.owner(nr, B, L, plan)
    dues = (("1.1", date(2027, 5, 24)), ("1.2", date(2027, 5, 31)), ("1.3", date(2027, 6, 7)), ("1.4", date(2027, 6, 14)),
            ("1.2B", date(2027, 5, 31)), ("1.3B", date(2027, 6, 7)), ("1.4B", date(2027, 6, 14)))
    for i, (nr, due) in enumerate(dues):
        s.due(nr, due, L, plan + timedelta(minutes=2 + i // 4))


# ============================================================================== seed

def _sent_in_the_story(*_args: Any, **_kwargs: Any) -> mail.Sent:
    """The seed writes past emails as sent by SMTP (like db/demo_writer.py) without sending anything."""
    return mail.Sent(make_msgid(domain="seed.demo"), mail.CHANNEL_SMTP)


def _create(login: str, ids: Mapping[str, int], *, wspolnota: int, budynek: int, piony: list[int], szablon: str,
            start: date | None, created: datetime) -> int:
    with events.at(created):
        return projects.create_project(login, wspolnota_id=wspolnota, budynek_id=budynek, piony=piony,
                                       owner_id=ids[login], start_plan=start, szablon=szablon, czas=created)


def _story(pid: int, login: str, write: Callable[[Story], Any]) -> Any:
    """One transaction per piece of history, statements pipelined (few round trips to the database)."""
    with db.tx(login, REASON) as conn, conn.pipeline():
        return write(Story(conn, pid))


def seed(log: Log = lambda _m: None) -> dict[str, int]:
    ids = {u["login"]: u["id"] for u in projects.users()}
    log("Projekty demo: S3, G27, J8, S5, UCH, L14, L16…")
    pid_s3 = _create(L, ids, wspolnota=2, budynek=3, piony=[1, 2, 3], szablon="remont", start=date(2026, 9, 1),
                     created=at(date(2026, 4, 14), "10:00"))
    k61 = _story(pid_s3, L, s3)
    # the cost split with the app's own code (four eyes: Lolek computes, Bolek approves)
    with events.at(at(date(2026, 11, 3), "11:00")):
        rozliczenie.compute_split(L, k61)
    with events.at(at(date(2026, 11, 4), "09:30")):
        rozliczenie.approve_split(B, k61, None)
    with events.at(at(date(2026, 11, 4), "09:50")):   # history: it went out by SMTP then; nothing is sent now
        rozliczenie.hand_over_split(L, k61, None, send=_sent_in_the_story)
    _story(pid_s3, L, s3_settle)

    pid = _create(B, ids, wspolnota=3, budynek=5, piony=[1, 2], szablon="remont_z_inspektorem", start=date(2027, 3, 15),
                  created=at(date(2026, 11, 18), "10:00"))
    _story(pid, B, g27)
    pid = _create(B, ids, wspolnota=4, budynek=7, piony=[1, 2, 3, 4, 5], szablon="remont", start=date(2027, 6, 7),
                  created=at(date(2027, 2, 2), "10:00"))
    _story(pid, B, j8)
    pid = _create(B, ids, wspolnota=2, budynek=4, piony=[1, 2, 3, 4, 5, 6], szablon="remont", start=None,
                  created=at(date(2027, 4, 12), "10:00"))
    _story(pid, B, s5)
    pid = _create(L, ids, wspolnota=4, budynek=7, piony=[], szablon="uchwala", start=None,
                  created=at(date(2027, 4, 28), "10:00"))
    _story(pid, L, uch)
    pid = _create(B, ids, wspolnota=1, budynek=1, piony=[3, 4, 5], szablon="remont_z_inspektorem",
                  start=date(2027, 7, 1), created=at(date(2027, 5, 10), "09:30"))
    _story(pid, B, l14)
    pid = _create(L, ids, wspolnota=1, budynek=2, piony=[1, 2, 3, 4], szablon="remont", start=date(2027, 9, 1),
                  created=at(date(2027, 5, 14), "13:00"))
    _story(pid, L, lambda s: s.project(L, at(date(2027, 5, 14), "13:01"),
                                       nazwa="Remont balkonów – WM Lipowa 14, bud. B (Lipowa 16), piony 1–4"))
    with events.at(at(date(2027, 5, 14), "13:02")):
        projects.add_contractor(L, pid)
    _story(pid, L, l16)

    return {"projekty": db.row("SELECT count(*) AS n FROM app.projekt")["n"],
            "kroki": db.row("SELECT count(*) AS n FROM app.krok_projektu")["n"],
            "zdarzenia": db.row("SELECT count(*) AS n FROM app.zdarzenie")["n"],
            "pliki": db.row("SELECT count(*) AS n FROM app.plik")["n"]}
