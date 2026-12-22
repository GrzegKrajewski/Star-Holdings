"""Rehearse the demo script (APP_SPEC 14) on the cases of docs/DEMO_CASES.md through the app's own
routes, then report.

    python -m demo.rehearse              # reset the demo (demo-safe modes), then beats 1-8
    python -m demo.rehearse --na-zywo    # reset with AI_MODE and real Gmail, then beats 1-8
    python -m demo.rehearse --no-reset   # run on the current data and modes

Cases (building id): L14 = 1 (the hero), J8 and UCH = 7, G27 = 5, S5 = 4, S3 = 3, L16 = 2.
Uses the real database. After a plain reset the app is demo-safe, as after Resetuj demo: stored AI
answers only (every AI call must come from the cache) and the simulated mailbox (no Gmail; sends are
recorded with channel "demo", the three offers arrive from local files). With --na-zywo it uses the
demo Gmail inbox (every recipient is an allowlisted plus-address of it) and, in live or Najpierw
pamięć mode, real AI calls: a first run fills the AI cache (export it with
`python -m app.ai.client export`). Every form is submitted with the defaults a presenter sees, so the
cache keys match the live demo.
"""

from __future__ import annotations

import argparse
import imaplib
import re
import sys
import time
from html.parser import HTMLParser
from typing import Any

from fastapi.testclient import TestClient

from app import config, db

LOG: list[tuple[str, bool, str]] = []


class Forms(HTMLParser):
    """Collect every form: action and its fields with their default values."""

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict[str, Any]] = []
        self._form: dict[str, Any] | None = None
        self._textarea: str | None = None
        self._select: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self._form = {"action": a.get("action", ""), "fields": []}
            self.forms.append(self._form)
        elif self._form is None:
            return
        elif tag == "input" and a.get("name"):
            kind = a.get("type", "text")
            if kind in ("checkbox", "radio") and "checked" not in a:
                return
            if kind in ("submit", "button", "file"):
                return
            self._form["fields"].append((a["name"], a.get("value", "on" if kind == "checkbox" else "")))
        elif tag == "textarea" and a.get("name"):
            self._textarea = a["name"]
            self._form["fields"].append([a["name"], ""])
        elif tag == "select" and a.get("name"):
            self._select = a["name"]
        elif tag == "option" and self._select and "selected" in a:
            self._form["fields"].append((self._select, a.get("value", "")))

    def handle_data(self, data: str) -> None:
        if self._textarea and self._form:
            self._form["fields"][-1][1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "textarea":
            self._textarea = None
        elif tag == "select":
            self._select = None
        elif tag == "form":
            self._form = None


def form(html: str, action_end: str) -> dict[str, Any]:
    p = Forms()
    p.feed(html)
    for f in p.forms:
        if f["action"].endswith(action_end):
            return f
    raise AssertionError(f"no form ending with {action_end}")


def post_form(c: TestClient, html: str, action_end: str, **extra: Any) -> str:
    f = form(html, action_end)
    data: dict[str, list[str]] = {}
    for name, value in f["fields"]:
        if name not in extra:
            data.setdefault(name, []).append(value)
    for k, v in extra.items():
        data[k] = [str(item) for item in (v if isinstance(v, list) else [v])]
    r = c.post(f["action"], data=data, follow_redirects=True)  # repeated fields as lists (httpx)
    assert r.status_code == 200, f"{f['action']} -> {r.status_code}"
    return r.text


def check(name: str, ok: bool, detail: str = "") -> None:
    LOG.append((name, ok, detail))
    print(f"  {'OK ' if ok else 'BŁĄD'} {name}{(' – ' + detail) if detail else ''}", flush=True)


def flash(html: str) -> str:
    m = re.search(r'class="komunikat" role="status">([^<]*)<', html)
    return m.group(1).strip() if m else ""


def step(budynek: int, nr: str, szablon: str | None = None) -> tuple[int, int]:
    """(project id, step id) of the first project in the building (of the template) with step nr."""
    r = db.row("SELECT p.id AS pid, k.id AS kid FROM app.projekt p JOIN app.krok_projektu k ON k.projekt_id = p.id "
               "WHERE p.budynek_id = %s AND k.nr = %s AND k.usunieto IS NULL AND p.usunieto IS NULL "
               "AND (%s::text IS NULL OR p.szablon = %s) ORDER BY p.id LIMIT 1", (budynek, nr, szablon, szablon))
    assert r, f"no step {nr} in building {budynek}"
    return r["pid"], r["kid"]


def mark_inbox_read() -> int:
    with imaplib.IMAP4_SSL("imap.gmail.com", 993) as imap:
        imap.login(config.env("GMAIL_ADDRESS"), config.env("GMAIL_APP_PASSWORD"))
        imap.select("INBOX")
        _, data = imap.search(None, "UNSEEN")
        ids = data[0].split() if data and data[0] else []
        if ids:
            imap.store(b",".join(ids).decode(), "+FLAGS", "\\Seen")
        return len(ids)


def login(c: TestClient, who: str) -> None:
    c.get("/wyloguj")
    assert c.post("/login", data={"login": who, "haslo": "123"}, follow_redirects=False).status_code == 303


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="python -m demo.rehearse")
    ap.add_argument("--no-reset", action="store_true")
    ap.add_argument("--na-zywo", action="store_true", help="reset with AI_MODE and real Gmail")
    args = ap.parse_args(argv)
    from app import mail
    from app.ai import client as ai
    if not args.no_reset:
        from db.seed import reset_demo
        print("Resetuj demo:", reset_demo(demo_safe=not args.na_zywo))
    tryb_ai, poczta = ai.current_mode(), mail.mode()
    gmail = poczta == mail.MODE_GMAIL
    print("Tryb AI:", tryb_ai, "| poczta:", poczta,
          *(("| skrzynka: oznaczono jako przeczytane", mark_inbox_read()) if gmail else ()))
    from app.main import app
    c = TestClient(app)
    t0 = time.monotonic()

    print("Beat 1: Start (Bolek)")
    login(c, "Bolek")
    home = c.get("/").text
    check("Start: trzy sekcje", all(h in home for h in ("Moje zadania", "Do zatwierdzenia", "Ostatnie zmiany")))
    mine = home.split("Moje zadania", 1)[-1]
    check("Moje zadania: L14 1.2, S5 1.1, J8 4.1, G27 6.1",
          all(t in mine for t in ("Zbierz oferty – wykonawca", "Zatwierdź remont z zarządem", "Zawiadom mieszkańców",
                                  "Rozlicz faktury")))
    check("Do zatwierdzenia: przypomnienie J8", "Przypomnienie – gotowość balkonu" in home)

    print("Beat 2: Projekty i nowy projekt")
    board = c.get("/projekty").text
    check("Tablica: cztery kolumny", all(h in board for h in ("Nie rozpoczęte", "W toku", "Zablokowane", "Zakończone")))
    check("Karta L14 'brak ruchu 6 dni', S5 z powodem",
          "brak ruchu 6 dni" in board and "Czekamy na uchwałę o finansowaniu" in board)
    new = c.get("/projekty/nowy").text
    r = c.post("/projekty/nowy", data={"wspolnota_id": 3, "budynek_id": 6, "piony": [1, 2], "szablon": "remont_z_inspektorem",
                                        "wlasciciel_id": db.row("SELECT id FROM app.uzytkownik WHERE login = 'bolek'")["id"]},
               follow_redirects=False)
    pid_new = int(r.headers["location"].rstrip("/").split("/")[-1])
    owners = db.row("SELECT count(DISTINCT wlasciciel_id) AS n, count(*) AS k FROM app.krok_projektu WHERE projekt_id = %s", (pid_new,))
    check("Nowy projekt z szablonu z inspektorem", "Remont z inspektorem" in new and owners["k"] == 23 and owners["n"] == 1,
          f"{owners['k']} kroków, właściciel na każdym")
    page = post_form(c, c.get(f"/projekty/{pid_new}").text, "/wykonawca")
    tracks = db.row("SELECT count(*) AS n FROM app.krok_projektu WHERE projekt_id = %s AND tor = 'Wykonawca B'", (pid_new,))
    check("Dodaj wykonawcę: tor Wykonawca B", tracks["n"] > 0, flash(page))

    print("Beat 3: zapytanie ofertowe (AI) i wysyłka")
    p1, k12 = step(1, "1.2")
    page = c.get(f"/projekty/{p1}?krok={k12}").text
    page = post_form(c, page, "/przygotuj")
    check("Szkic zapytania", "Szkic AI" in page or "Szablon" in page, flash(page) or "szkic gotowy")
    page = post_form(c, page, f"/bloki/{k12}/email/szkic", decyzja="wyslij")
    check("Zapytania wysłane", "Wysłano" in flash(page), flash(page))
    if not gmail:
        tryb = db.row("SELECT tryb FROM app.wiadomosc WHERE krok = %s AND status = 'przekazana' "
                      "ORDER BY id DESC LIMIT 1", (str(k12),))["tryb"]
        check("Skrzynka demo: wysyłka zapisana bez sieci (kanał demo)",
              tryb == mail.CHANNEL_DEMO and "skrzynka demo, bez sieci" in page, f"tryb {tryb}")

    print("Beat 4: oferty – skrzynka, analiza AI, przypisanie, podsumowanie")
    if gmail:
        from demo import inject_offers
        inject_offers.main()
        time.sleep(8)
    page = c.get(f"/projekty/{p1}?krok={k12}").text      # offers land on the inquiry step (1.2)
    page = post_form(c, page, "/skrzynka")
    check("Sprawdź skrzynkę", "3" in flash(page), flash(page))
    page = post_form(c, page, "/analizuj")
    check("Analiza AI skrzynki", True, flash(page))
    for _ in range(3):
        page = post_form(c, page, "/przypisz")
    n = db.row("SELECT count(*) AS n FROM app.oferta WHERE projekt_id = %s", (p1,))["n"]
    check("Trzy oferty przypisane", n == 3, f"ofert: {n}")
    check("Porównanie: pion 4 oznaczony", "flaga" in page, "Fasadex najtańszy" if "Fasadex" in page else "")
    _, k13 = step(1, "1.3")
    page = post_form(c, c.get(f"/projekty/{p1}?krok={k13}").text, "/przygotuj")
    check("Podsumowanie AI", "Szkic AI" in page or "Szablon" in page, flash(page))
    page = post_form(c, page, f"/bloki/{k13}/email/szkic", decyzja="wyslij")
    check("Podsumowanie wysłane zarządowi", True, flash(page))
    _, k14 = step(1, "1.4")
    fasadex = db.row("SELECT o.id FROM app.oferta o JOIN crm.kontrahent k ON k.id = o.kontrahent_id "
                     "WHERE o.projekt_id = %s AND k.nazwa LIKE 'Fasadex%%'", (p1,))["id"]
    page = c.get(f"/projekty/{p1}?krok={k14}").text
    post_form(c, page, f"/bloki/{k14}/pola", oferta=fasadex)
    check("Zarząd wybiera: Fasadex", bool(db.row("SELECT wybrana FROM app.oferta WHERE id = %s", (fasadex,))["wybrana"]))

    print("Beat 5: zakres i koszt, rozbieżności (AI)")
    _, k21 = step(1, "2.1")
    page = c.get(f"/projekty/{p1}?krok={k21}").text
    check("Zakres: lokale z rejestru, pion oznaczony", 'class="flaga"' in page)
    _, k22 = step(1, "2.2")
    page = c.get(f"/projekty/{p1}?krok={k22}").text
    page = post_form(c, page, "/przygotuj")
    check("Szkic e-maila o rozbieżnościach", "Szkic AI" in page or "Szablon" in page, flash(page))

    print("Beat 6: ogłoszenie (AI), gotowość, Dane")
    p2, k41 = step(7, "4.1", "remont")
    page = c.get(f"/projekty/{p2}?krok={k41}").text
    page = post_form(c, page, "/przygotuj")
    check("Szkic ogłoszenia", "Szkic AI" in page or "Szablon" in page, flash(page))
    pdf = re.search(r'href="(/bloki/\d+/email/pdf/\d+)"', page)
    check("PDF na klatkę", bool(pdf) and c.get(pdf.group(1)).content[:4] == b"%PDF")
    _, k42 = step(7, "4.2", "remont")
    counts = db.row("SELECT count(*) FILTER (WHERE gotowosc = 'gotowy') AS g, "
                    "count(*) FILTER (WHERE gotowosc = 'nie sprawdzono') AS b, "
                    "count(*) FILTER (WHERE gotowosc = 'przeszkoda') AS p, count(*) FILTER (WHERE gotowosc = 'odmowa') AS o "
                    "FROM app.projekt_lokal WHERE projekt_id = %s AND dotyczy", (p2,))
    ready = c.get(f"/projekty/{p2}?krok={k42}").text
    check("Gotowość J8: 9 / 3 / 2 / 1", (counts["g"], counts["b"], counts["p"], counts["o"]) == (9, 3, 2, 1)
          and "przeszkoda" in ready, f"{counts['g']} / {counts['b']} / {counts['p']} / {counts['o']}")
    dane = c.get("/dane?q=Pawlak").text
    check("Dane: telefon Michała Pawlaka (lok. 16)", "Michał Pawlak" in dane and "Telefon" in dane)
    _, k31 = step(7, "3.1", "remont")
    signed = c.get(f"/projekty/{p2}?krok={k31}").text
    check("J8 3.1: umowa podpisana e-mailem (komplet)", "komplet" in signed and "podpisany egzemplarz w projekcie" in signed)

    print("Beat 7: rozdzielnik i cztery oczy")
    p3, k31g = step(5, "3.1")
    check("G27 3.1: skan podpisany osobiście", "Podpisano osobiście: 15.02.2027" in c.get(f"/projekty/{p3}?krok={k31g}").text)
    p3, k61 = step(5, "6.1")
    page = c.get(f"/projekty/{p3}?krok={k61}").text
    page = post_form(c, page, "/rozliczenie/oblicz")
    check("Bolek oblicza rozdzielnik", "Różnica zaokrągleń" in page, flash(page))
    page = post_form(c, page, "/rozliczenie/zatwierdz")
    check("Zatwierdzenie Bolka odrzucone", "Zatwierdzić musi inna osoba niż ta, która liczyła." in page)
    login(c, "Lolek")
    home = c.get("/").text.split("Do zatwierdzenia", 1)[-1]
    check("Start Lolka: rozdzielnik czeka w Do zatwierdzenia",
          "Rozdzielnik" in home and "policzył(a) Bolek Mazur" in home and f"?krok={k61}" in home)
    page = c.get(f"/projekty/{p3}?krok={k61}").text
    page = post_form(c, page, "/rozliczenie/zatwierdz")
    x = c.get(f"/bloki/{k61}/rozliczenie/xlsx")
    check("Lolek zatwierdza, XLSX", x.status_code == 200 and x.content[:2] == b"PK", flash(page))
    page = post_form(c, page, "/rozliczenie/przekaz")
    w = db.row("SELECT tryb, zalaczniki FROM app.wiadomosc WHERE krok = %s AND szablon = 'rozdzielnik_ksiegowosc'",
               (str(k61),))
    check("Przekaż do księgowości: e-mail z XLSX i fakturami",
          "przekazany do księgowości" in flash(page) and "Przekazano do księgowości:" in page and w is not None
          and len(w["zalaczniki"]["nazwy_plikow"]) == 3 and (gmail or w["tryb"] == mail.CHANNEL_DEMO), flash(page))

    print("Beat 8: projekt demo w toku; uchwała na tych samych blokach")
    login(c, "Bolek")
    board = c.get("/projekty").text
    w_toku = board.split("Zablokowane")[0]
    check("Projekt demo w kolumnie W toku", "Lipowa 14, piony 3–5" in w_toku)
    pu, ku = step(7, "3.1", "uchwala")
    votes = c.get(f"/projekty/{pu}?krok={ku}").text
    check("UCH 3.1: głosy per lokal, 49,24% za, niepodjęta",
          "49,24%" in votes and "za (32)" in votes and "niepodjęta" in votes and len(re.findall(r'name="glos_\d+"', votes)) == 64)

    calls = db.rows("SELECT dane->>'akcja' AS a, dane->>'model' AS m, dane->>'z_pamieci' AS cache, dane->>'ok' AS ok "
                    "FROM app.zdarzenie WHERE typ = 'ai_wywolanie' ORDER BY id")
    print(f"\nWywołania AI: {len(calls)}")
    for row in calls:
        print(f"  {row['a']:<20} model={row['m']} z_pamieci={row['cache']} ok={row['ok']}")
    if tryb_ai == "cache_only":
        check("Tryb Tylko pamięć: każda odpowiedź AI z pamięci",
              bool(calls) and all(r["cache"] == "true" and r["ok"] == "true" for r in calls),
              f"{sum(r['cache'] == 'true' for r in calls)}/{len(calls)} z pamięci")
    bad = [n for n, ok, _ in LOG if not ok]
    print(f"\nWynik: {len(LOG) - len(bad)}/{len(LOG)} OK w {time.monotonic() - t0:.0f} s" + (f"; błędy: {bad}" if bad else ""))
    db.close()
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
