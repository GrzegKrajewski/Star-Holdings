"""Writes one demo project's history with the times of the story (used by db/demo_projects.py).

Each method does what the matching app action does (same rows, same event types and event data), but
with a time from the story instead of the demo clock, and without network calls: sent mail is stored as
sent, incoming mail as already read and assigned. Statements run in pipeline mode inside the seed's
transaction, so a whole project costs a few round trips to the database; only rows whose id is needed
later are read back. Money comes from app.money and app.bloki.koszt, never from this file.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, time
from decimal import Decimal
from functools import lru_cache
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app import config, events, ksef, projects
from app.ai import client as ai
from app.bloki import koszt, pola

DOCS = config.ROOT / "demo" / "dokumenty"
SMTP = "smtp"
PDF = "application/pdf"
NIE_ROZPOCZETY = "nie_rozpoczety"


def at(day: date, hm: str = "10:00") -> datetime:
    h, m = hm.split(":")
    return datetime.combine(day, time(int(h), int(m)))


@lru_cache(maxsize=1)
def manifest() -> dict[str, Any]:
    return json.loads((DOCS / "manifest.json").read_text(encoding="utf-8"))


def case_file(name: str, projekt: str | None = None, krok: str | None = None) -> dict[str, Any]:
    """The manifest entry of a case document (manifest.json → sprawy), or of an offer or invoice (files)."""
    for e in manifest()["sprawy"]:
        if e["plik"] == name and (projekt is None or e["projekt"] == projekt) and (krok is None or e["krok"] == krok):
            return e
    for e in manifest()["files"]:
        if e["file"] == name:
            return {"plik": name, "mime": e["mime"], **e}
    raise KeyError(f"{name} nie ma w manifest.json – uruchom python -m demo.make_documents")


def file_bytes(name: str) -> bytes:
    return (DOCS / name).read_bytes()


def ai_meta() -> dict[str, Any]:
    """What drafts.create stores for an AI draft (the historical drafts were written by the default model)."""
    return {"ai": {"ok": True, "model": ai.default_model(), "z_pamieci": False, "zapasowy": False, "komunikat": None}}


class Story:
    """One project's history. `nr` is the step number of the template ('1.2', or '1.2B' on a copied track)."""

    def __init__(self, conn: psycopg.Connection[Any], pid: int) -> None:
        self.conn, self.pid = conn, pid
        self.p = conn.execute(projects.PROJECT_SQL + " AND p.id = %s", (pid,)).fetchone()
        self.steps = {s["nr"]: dict(s) for s in conn.execute(
            f"SELECT {projects.STEP_COLS} FROM app.krok_projektu WHERE projekt_id = %s AND usunieto IS NULL "
            "ORDER BY etap_nr, kolejnosc, id", (pid,)).fetchall()}
        self.users = {u["login"]: u["id"] for u in conn.execute("SELECT id, login FROM app.uzytkownik").fetchall()}
        self.lokale = {r["numer_lokalu"]: dict(r) for r in conn.execute(
            "SELECT lokal_id, numer_lokalu, pion, pietro, email, wlasciciel, gotowosc, glos "
            "FROM app.v_lokal_projektu WHERE projekt_id = %s AND dotyczy ORDER BY numer_lokalu", (pid,)).fetchall()}
        self._actor: str | None = None

    # --- basics -------------------------------------------------------------------------------

    def kid(self, nr: str) -> int:
        return int(self.steps[nr]["id"])

    def actor(self, login: str) -> None:
        """app.actor for the audit trigger follows whoever acts in the story."""
        if login != self._actor:
            self.conn.execute("SELECT set_config('app.actor', %s, true)", (login,))
            self._actor = login

    def event(self, typ: str, aktor: str, when: datetime, nr: str | None = None, *,
              zrodlo: str = events.CZLOWIEK, **dane: Any) -> None:
        self.actor(aktor)
        self.conn.execute(
            "INSERT INTO app.zdarzenie (projekt_id, typ, krok, aktor, dane, czas) VALUES (%s, %s, %s, %s, %s, %s)",
            (self.pid, typ, None if nr is None else str(self.kid(nr)), aktor, Jsonb({"zrodlo": zrodlo, **dane}), when))

    def project(self, aktor: str, when: datetime, **cols: Any) -> None:
        """Project columns (nazwa, koniec_plan, …) with one projekt_edytowany event."""
        self.actor(aktor)
        for col, value in cols.items():   # column names come from this file, never from input
            self.conn.execute(f"UPDATE app.projekt SET {col} = %s WHERE id = %s", (value, self.pid))
        self.event("projekt_edytowany", aktor, when, pola=sorted(cols))

    # --- step status ----------------------------------------------------------------------------

    def touch(self, nr: str, aktor: str, when: datetime) -> None:
        """A step goes w_toku at its first action (APP_SPEC 6.1)."""
        s = self.steps[nr]
        if s["status"] == NIE_ROZPOCZETY:
            self.actor(aktor)
            self.conn.execute("UPDATE app.krok_projektu SET status = 'w_toku', rozpoczeto = %s WHERE id = %s",
                              (when, s["id"]))
            s.update(status="w_toku", rozpoczeto=when)
            self.event("krok_rozpoczety", aktor, when, nr)

    def finish(self, nr: str, aktor: str, when: datetime, komentarz: str | None = None) -> None:
        self.touch(nr, aktor, when)
        self.conn.execute("UPDATE app.krok_projektu SET status = 'zakonczony', zakonczono = %s, komentarz = %s "
                          "WHERE id = %s", (when, komentarz, self.kid(nr)))
        self.steps[nr]["status"] = "zakonczony"
        self.event("krok_zakonczony", aktor, when, nr, **({"komentarz": komentarz} if komentarz else {}))

    def skip(self, nr: str, aktor: str, when: datetime, powod: str) -> None:
        assert self.steps[nr]["opcjonalny"], f"{nr} nie jest opcjonalny"
        self.actor(aktor)
        self.conn.execute("UPDATE app.krok_projektu SET status = 'pominiety', zakonczono = %s, komentarz = %s "
                          "WHERE id = %s", (when, powod, self.kid(nr)))
        self.steps[nr]["status"] = "pominiety"
        self.event("krok_pominiety", aktor, when, nr, powod=powod)

    def owner(self, nr: str, login: str, aktor: str, when: datetime) -> None:
        s = self.steps[nr]
        new = self.users[login]
        if new == s["wlasciciel_id"]:
            return
        self.actor(aktor)
        self.conn.execute("UPDATE app.krok_projektu SET wlasciciel_id = %s WHERE id = %s", (new, s["id"]))
        self.event("krok_wlasciciel", aktor, when, nr, z=s["wlasciciel_id"], na=new)
        s["wlasciciel_id"] = new

    def due(self, nr: str, termin: date, aktor: str, when: datetime) -> None:
        self.actor(aktor)
        self.conn.execute("UPDATE app.krok_projektu SET termin = %s WHERE id = %s", (termin, self.kid(nr)))
        self.steps[nr]["termin"] = termin
        self.event("krok_termin", aktor, when, nr, termin=termin.isoformat())

    # --- files and comments -----------------------------------------------------------------------

    def file(self, nr: str, aktor: str, when: datetime, name: str, *, data: bytes | None = None,
             mime: str | None = None) -> None:
        """A file on the step (projects.add_file), from demo/dokumenty unless `data` is given."""
        content = file_bytes(name) if data is None else data
        self.touch(nr, aktor, when)
        self.actor(aktor)
        self.conn.execute(
            "WITH f AS (INSERT INTO app.plik (projekt_id, krok, nazwa, typ_mime, rozmiar, dane, dodal, dodano) "
            "           VALUES (%(p)s, %(k)s, %(n)s, %(m)s, %(r)s, %(d)s, %(a)s, %(t)s) RETURNING id) "
            "INSERT INTO app.zdarzenie (projekt_id, typ, krok, aktor, dane, czas) "
            "SELECT %(p)s, 'plik_dodany', %(k)s, %(a)s, "
            "       jsonb_build_object('zrodlo', 'czlowiek', 'plik_id', f.id, 'nazwa', %(n)s::text), %(t)s FROM f",
            {"p": self.pid, "k": str(self.kid(nr)), "n": name, "m": mime or (PDF if name.endswith(".pdf") else
                                                                              "application/xml"),
             "r": len(content), "d": content, "a": aktor, "t": when})

    def doc(self, nr: str, name: str, projekt: str) -> None:
        """A case document as the manifest says: who added it to which step, and when."""
        e = case_file(name, projekt, nr.rstrip("B"))
        self.file(nr, e["dodal"], datetime.fromisoformat(e["dodano"]), name)

    def comment(self, nr: str, aktor: str, when: datetime, tresc: str) -> None:
        self.touch(nr, aktor, when)
        self.actor(aktor)
        self.conn.execute(
            "WITH n AS (INSERT INTO app.notatka (projekt_id, krok, autor, tresc, utworzono) "
            "           VALUES (%(p)s, %(k)s, %(a)s, %(c)s, %(t)s) RETURNING id) "
            "INSERT INTO app.zdarzenie (projekt_id, typ, krok, aktor, dane, czas) "
            "SELECT %(p)s, 'notatka_dodana', %(k)s, %(a)s, jsonb_build_object('zrodlo', 'czlowiek', 'notatka_id', n.id), "
            "       %(t)s FROM n",
            {"p": self.pid, "k": str(self.kid(nr)), "a": aktor, "c": tresc, "t": when})

    # --- block pola -----------------------------------------------------------------------------

    def fields(self, nr: str, aktor: str, when: datetime, **values: Any) -> None:
        """Block pola (pola.save): typed values on the step, a few also on the project; an `oferta` field
        marks that offer chosen on the step's track."""
        s = self.steps[nr]
        cfg = {f["klucz"]: f for f in (s["bloki"] or {}).get("pola") or []}
        dane = dict(s["dane"] or {})
        changed: list[str] = []
        self.touch(nr, aktor, when)
        for key, raw in values.items():
            f = cfg[key]
            value = pola.parse(f["typ"], str(raw), f["etykieta"])
            if f["typ"] == "oferta":
                self.choose_offer(nr, aktor, when, int(value))
            if dane.get(key) != value:
                dane[key] = value
                changed.append(f["etykieta"])
            if key in pola.PROJECT_COLUMNS:
                self.conn.execute(f"UPDATE app.projekt SET {pola.PROJECT_COLUMNS[key]} = %s WHERE id = %s",
                                  (value, self.pid))
        self.conn.execute("UPDATE app.krok_projektu SET dane = %s WHERE id = %s", (Jsonb(dane), s["id"]))
        s["dane"] = dane
        # the event lists the labels in the template's order, like pola.save
        self.event("pola_zapisane", aktor, when, nr, pola=[f["etykieta"] for f in cfg.values() if f["etykieta"] in changed])

    def choose_offer(self, nr: str, aktor: str, when: datetime, oferta_id: int) -> None:
        tor = self.steps[nr]["tor"]
        firma = self.conn.execute("SELECT k.nazwa FROM app.oferta o JOIN crm.kontrahent k ON k.id = o.kontrahent_id "
                                  "WHERE o.id = %s", (oferta_id,)).fetchone()["nazwa"]
        self.conn.execute("UPDATE app.oferta SET wybrana = (id = %s) WHERE projekt_id = %s AND tor IS NOT DISTINCT FROM %s",
                          (oferta_id, self.pid, tor))
        self.event("oferta_wybrana", aktor, when, nr, oferta_id=oferta_id, firma=firma, tor=tor)

    # --- block email ------------------------------------------------------------------------------

    def sent(self, nr: str, aktor: str, created: datetime, sent_at: datetime, szablon: str, temat: str, tresc: str,
             to: Sequence[str], *, ai_draft: bool = False, edited: bool = False, extra: Mapping[str, Any] | None = None) -> int:
        """A message drafted (by AI or from a plain template) and sent with Wyślij: drafts.create + drafts.send."""
        meta = {**(ai_meta() if ai_draft else {}), **(extra or {})}
        self.touch(nr, aktor, created)
        self.actor(aktor)
        wid = self.conn.execute(
            "INSERT INTO app.wiadomosc (projekt_id, krok, szablon, kanal, do_adres, temat, tresc_szkic, tresc_wyslana, "
            "zalaczniki, status, tryb, utworzyl, przekazal, utworzono, przekazano, edytowano) "
            "VALUES (%s, %s, %s, 'email', %s, %s, %s, %s, %s, 'przekazana', %s, %s, %s, %s, %s, %s) RETURNING id",
            (self.pid, str(self.kid(nr)), szablon, ", ".join(to), temat, tresc, tresc, Jsonb(meta), SMTP, aktor, aktor,
             created, sent_at, edited)).fetchone()["id"]
        self.event("szkic_utworzony", aktor, created, nr, zrodlo=events.AI if ai_draft else events.CZLOWIEK,
                   wiadomosc_id=wid, akcja=szablon)
        self.event("email_wyslany", aktor, sent_at, nr, wiadomosc_id=wid, adresaci=len(to), akcja=szablon, kanal=SMTP)
        if ai_draft:
            self.event("ai_wynik", aktor, sent_at, nr, akcja=szablon, wynik="edited" if edited else "accepted")
        return int(wid)

    def draft(self, nr: str, aktor: str, when: datetime, szablon: str, temat: str, tresc: str,
              extra: Mapping[str, Any] | None = None) -> int:
        """A draft waiting for a click (Do zatwierdzenia)."""
        self.touch(nr, aktor, when)
        self.actor(aktor)
        wid = self.conn.execute(
            "INSERT INTO app.wiadomosc (projekt_id, krok, szablon, kanal, temat, tresc_szkic, zalaczniki, status, "
            "utworzyl, utworzono) VALUES (%s, %s, %s, 'email', %s, %s, %s, 'szkic', %s, %s) RETURNING id",
            (self.pid, str(self.kid(nr)), szablon, temat, tresc, Jsonb(dict(extra or {})), aktor, when)).fetchone()["id"]
        self.event("szkic_utworzony", aktor, when, nr, wiadomosc_id=wid, akcja=szablon)
        return int(wid)

    def incoming(self, nr: str, aktor: str, when: datetime, sender: str, subject: str, body: str,
                 files: Iterable[str], klasyfikacja: Mapping[str, Any] | None = None) -> tuple[int, list[int]]:
        """An email read by Sprawdź skrzynkę and assigned to the step; its attachments go to the step."""
        self.actor(aktor)
        ids = []
        for name in files:
            content = file_bytes(name)
            ids.append(int(self.conn.execute(
                "INSERT INTO app.plik (projekt_id, krok, nazwa, opis, typ_mime, rozmiar, dane, dodal, dodano) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (self.pid, str(self.kid(nr)), name, f"Załącznik e-maila: {subject}"[:500], PDF, len(content), content,
                 aktor, when)).fetchone()["id"]))
        eid = self.conn.execute(
            "INSERT INTO app.email_przychodzacy (message_id, od, do_adres, temat, tresc, otrzymano, pliki, projekt_id, "
            "krok_id, klasyfikacja, status) VALUES (%s, %s, %s, %s, %s, %s, %s::bigint[], %s, %s, %s, 'przypisany') "
            "RETURNING id",
            (f"<demo-{self.p['kod']}-{self.kid(nr)}-{len(ids)}-{when:%Y%m%d%H%M}@seed.demo>", sender, config.demo_inbox(),
             subject, body, when, ids, self.pid, self.kid(nr), Jsonb(dict(klasyfikacja)) if klasyfikacja else None)
        ).fetchone()["id"]
        return int(eid), ids

    def offer(self, nr: str, aktor: str, received: datetime, assigned: datetime, k: Mapping[str, Any],
              dane: Mapping[str, Any], file: str, subject: str, body: str, *, triage: str) -> int:
        """An offer that came back to the inquiry: the email, its PDF and app.oferta (oferty.assign_email)."""
        klas = {"indeks": 1, "projekt_kod": self.p["kod"], "krok_nr": nr, "krok_nazwa": self.steps[nr]["nazwa"],
                "rodzaj": "oferta", "firma": k["nazwa"], "uzasadnienie": triage, "oferta": dict(dane),
                "projekt_id": self.pid, "krok_id": self.kid(nr)}
        eid, files = self.incoming(nr, aktor, received, f"{k['nazwa']} <{k['email']}>", subject, body, [file], klas)
        oid = int(self.conn.execute(
            "INSERT INTO app.oferta (projekt_id, kontrahent_id, data, status, plik_id, wpisal, wpisano, gwarancja_lat, "
            "termin_tyg, waznosc_dni, dane, tor, email_id) VALUES (%s, %s, %s, 'wpisana', %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "RETURNING id",
            (self.pid, k["id"], date.fromisoformat(dane["data"]), files[0], aktor, assigned, dane.get("gwarancja_lat"),
             int(str(dane["termin_realizacji"]).split()[0]), int(str(dane["waznosc"]).split()[0]), Jsonb(dict(dane)),
             self.steps[nr]["tor"], eid)).fetchone()["id"])
        with self.conn.cursor() as cur:
            cur.executemany("INSERT INTO app.oferta_pozycja (oferta_id, lp, cena_jedn_netto, ilosc_w_ofercie) "
                            "VALUES (%s, %s, %s, %s)",
                            [(oid, lp, Decimal(p["cena_jedn_netto"]), Decimal(p["ilosc"]))
                             for lp, p in enumerate(dane["pozycje"], start=1)])
        self.touch(nr, aktor, assigned)
        self.event("oferta_przypisana", aktor, assigned, nr, oferta_id=oid, email_id=eid, kontrahent_id=k["id"],
                   firma=k["nazwa"], poprawiono=False)
        return oid

    def signed_by_email(self, nr: str, aktor: str, received: datetime, attached: datetime, klucz: str, strona: str,
                        sender: str, subject: str, body: str, file: str) -> None:
        """A signed copy that came back to the inbox (email.attach_signed)."""
        eid, _ = self.incoming(nr, aktor, received, sender, subject, body, [file])
        self.touch(nr, aktor, attached)
        self.event("podpis_otrzymany", aktor, attached, nr, klucz=klucz, strona=strona, email_id=eid)

    def signed_in_person(self, nr: str, aktor: str, when: datetime, file: str, kiedy: date, miejsce: str) -> None:
        """Signed in person: the scan with the date and place (email.signed_in_person)."""
        self.file(nr, aktor, when, file)
        self.event("podpis_osobiscie", aktor, when, nr, data=kiedy.strftime("%d.%m.%Y"), miejsce=miejsce, plik=file)

    # --- block lista_lokali --------------------------------------------------------------------

    def readiness(self, nr: str, aktor: str, when: datetime, numer: int, status: str, kanal: str,
                  opis: str | None = None) -> None:
        lok = self.lokale[numer]
        self.touch(nr, aktor, when)
        self.conn.execute("UPDATE app.projekt_lokal SET gotowosc = %s, gotowosc_kanal = %s, gotowosc_data = %s, "
                          "gotowosc_opis = %s WHERE projekt_id = %s AND lokal_id = %s",
                          (status, kanal, when.date(), opis, self.pid, lok["lokal_id"]))
        self.event("gotowosc_zmieniona", aktor, when, nr, lokal=numer, lokal_id=lok["lokal_id"], z=lok["gotowosc"],
                   na=status, kanal=kanal, data=when.date().isoformat())
        lok["gotowosc"] = status

    def vote(self, nr: str, aktor: str, when: datetime, numer: int, glos: str, kanal: str, kiedy: date) -> None:
        lok = self.lokale[numer]
        self.touch(nr, aktor, when)
        self.conn.execute("UPDATE app.projekt_lokal SET glos = %s, glos_kanal = %s, glos_data = %s "
                          "WHERE projekt_id = %s AND lokal_id = %s", (glos, kanal, kiedy, self.pid, lok["lokal_id"]))
        self.event("glos_zapisany", aktor, when, nr, lokal=numer, lokal_id=lok["lokal_id"], z=lok["glos"], na=glos,
                   kanal=kanal, data=kiedy.isoformat())
        lok["glos"] = glos

    def accepted_m2(self, nr: str, aktor: str, when: datetime, m2: Mapping[int, Decimal]) -> None:
        """m² przyjęte at odbiór for every lokal (lista_lokali.save with the m2_przyjete column)."""
        self.touch(nr, aktor, when)
        rows = self.conn.execute(koszt.LOKALE_SQL, (self.pid,)).fetchall()
        rozne = []
        for r in rows:
            value = m2[r["numer_lokalu"]]
            self.conn.execute("UPDATE app.projekt_lokal SET m2_obmiar = %s WHERE projekt_id = %s AND lokal_id = %s",
                              (value, self.pid, r["lokal_id"]))
            if value != koszt.contracted_m2(r):
                rozne.append(r["numer_lokalu"])
        self.event("odbior_zapisany", aktor, when, nr, rozne=rozne, lokale=len(rows), zmienione=len(rows))

    def confirm_scope(self, nr: str, aktor: str, when: datetime) -> Decimal:
        """Potwierdź zakres i koszt (lista_lokali.confirm_scope): the cost from the chosen offer. Returns net."""
        rows = koszt.lokale_rows(self.conn, self.pid)
        oferta = koszt.chosen_offer(self.conn, self.pid, inspector=False)
        assert oferta is not None, "najpierw wybierz ofertę"
        scope = koszt.compute_scope(rows, oferta["dane"] or {}, no_offer="")
        k = scope.koszt
        assert k is not None, scope.blad
        self.touch(nr, aktor, when)
        self.event("zakres_potwierdzony", aktor, when, nr, piony=sorted(scope.ewidencja), lokale=len(rows),
                   m2=str(k.m2_razem), oferta_id=oferta["id"], firma=oferta["firma"], cena_m2=str(k.cena_m2_netto),
                   stawka_vat=str(k.stawka_vat), netto=str(k.netto), vat=str(k.vat), brutto=str(k.brutto),
                   rozbieznosci=sorted(scope.flagged))
        return k.netto

    # --- contracts and invoices -------------------------------------------------------------------

    def contract(self, nr: str, aktor: str, when: datetime, numer: str, kontrahent_id: int, kiedy: date,
                 netto: Decimal, stawka: Decimal) -> None:
        """The app.umowa row KSeF invoices are matched to (koszt.ensure_umowa, when the cover letter is drafted)."""
        self.actor(aktor)
        uid = self.conn.execute(
            "INSERT INTO app.umowa (projekt_id, kontrahent_id, numer, data, wartosc_netto, stawka_vat) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id", (self.pid, kontrahent_id, numer, kiedy, netto, stawka)
        ).fetchone()["id"]
        self.touch(nr, aktor, when)
        self.event("umowa_utworzona", aktor, when, nr, umowa_id=uid, numer=numer, kontrahent_id=kontrahent_id,
                   wartosc_netto=str(netto), stawka_vat=str(stawka))

    def invoice(self, nr: str, aktor: str, when: datetime, name: str, *, shared: bool, shared_at: datetime) -> None:
        """Wczytaj fakturę (rozliczenie.load_invoice), then mark it shared with the owners if it is."""
        raw = file_bytes(name)
        inv = ksef.parse_invoice(raw)
        match = ksef.match_contract(inv, self.conn.execute(koszt.CONTRACTS_SQL, (self.pid,)).fetchall())
        seller = self.conn.execute(r"SELECT id FROM crm.kontrahent WHERE regexp_replace(nip, '\D', '', 'g') = %s",
                                   (inv.seller_nip,)).fetchone()
        self.touch(nr, aktor, when)
        self.actor(aktor)
        fid = self.conn.execute(
            "INSERT INTO app.plik (projekt_id, krok, nazwa, typ_mime, rozmiar, dane, dodal, dodano) "
            "VALUES (%s, %s, %s, 'application/xml', %s, %s, %s, %s) RETURNING id",
            (self.pid, str(self.kid(nr)), name, len(raw), raw, aktor, when)).fetchone()["id"]
        umowa = (match.contract or {}).get("numer")
        kontrola = {"dopasowana": match.matched, "umowa": umowa, "umowa_id": (match.contract or {}).get("id"),
                    "roznica": None if match.difference is None else str(match.difference),
                    "roznica_proc": None if match.difference_pct is None else str(match.difference_pct),
                    "flagi": list(match.flags)}
        row = inv.faktura_row()
        faktura_id = self.conn.execute(
            "INSERT INTO app.faktura (projekt_id, kontrahent_id, numer, data, rodzaj, netto, vat, brutto, linie, "
            "kontrola, plik_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (self.pid, seller["id"], row["numer"], row["data"], "KOR" if row["rodzaj"] == "KOR" else "VAT", row["netto"],
             row["vat"], row["brutto"], Jsonb(row["linie"]), Jsonb(kontrola), fid)).fetchone()["id"]
        self.event("faktura_wczytana", aktor, when, nr, faktura_id=faktura_id, numer=inv.number, plik_id=fid,
                   dopasowana=match.matched, umowa=umowa)
        if shared:
            self.conn.execute("UPDATE app.faktura SET dzielona_z_wlascicielami = true WHERE id = %s", (faktura_id,))
            self.event("faktura_dzielona", aktor, shared_at, nr, faktura_id=faktura_id, numer=inv.number, dzielona=True)
