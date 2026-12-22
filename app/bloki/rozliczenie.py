"""Block `rozliczenie`: KSeF invoices matched to the contracts (±1%), the cost split per lokal to the
grosz, four-eyes approval and the XLSX for accounting (APP_SPEC 6.6, 10; checks 17-18).

Invoices: load the XML, see whether it matches a contract, mark the ones shared with owners. Then
Oblicz stores a rozdzielnik ('szkic'), someone else Zatwierdź (four eyes), Pobierz XLSX, Przekaż do
księgowości. Every amount comes from app.money; nothing is recomputed once stored.

Przekaż do księgowości emails the accounting office (crm.kontrahent, typ 'księgowość') through
app.mail.send: the rozdzielnik XLSX from the app's own export and the project's KSeF invoices. In the
simulated mailbox the send is recorded with no network call. The sent message (app.wiadomosc) and
the XLSX (app.plik) stay on the step, and one event names the recipient, the files and the channel.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Form, Request, UploadFile
from fastapi.responses import Response
from psycopg.types.json import Jsonb

from app import db, docs_out, drafts, events, ksef, mail, money, projects
from app.bloki import back, koszt, register, run, step
from app.web import CurrentUser, flash

router = APIRouter()
Conn = psycopg.Connection[Any]
Row = Mapping[str, Any]


def _invoice_view(f: Row) -> dict[str, Any]:
    k = f["kontrola"] or {}
    pct = koszt.to_dec(k.get("roznica_proc"))
    return {"id": f["id"], "numer": f["numer"], "data": f["data"], "firma": f["firma"], "nip": f["nip"],
            "netto": koszt.fmt(f["netto"]), "brutto": koszt.fmt(f["brutto"]), "umowa": k.get("umowa"),
            "zgodna": bool(k.get("dopasowana")), "roznica_proc": koszt.fmt_signed(pct) if pct else "",
            "flagi": list(k.get("flagi") or []), "dzielona": f["dzielona_z_wlascicielami"], "plik_id": f["plik_id"]}


def load_invoice(aktor: str, kid: int, nazwa: str, raw: bytes) -> str:
    """Parse a KSeF XML, match it to the project's contracts and store it with the file. Raises
    ksef.InvoiceError or projects.ActionError (Polish messages)."""
    if not raw:
        raise projects.ActionError("Plik jest pusty.")
    if len(raw) > projects.MAX_FILE_BYTES:
        raise projects.ActionError("Plik jest większy niż 25 MB.")
    inv = ksef.parse_invoice(raw)
    with db.tx(aktor, "Wczytaj fakturę") as conn:
        s = projects._lock_step(conn, kid)
        pid = s["projekt_id"]
        match = ksef.match_contract(inv, conn.execute(koszt.CONTRACTS_SQL, (pid,)).fetchall())
        seller = conn.execute(r"SELECT id FROM crm.kontrahent WHERE regexp_replace(nip, '\D', '', 'g') = %s",
                              (inv.seller_nip,)).fetchone()
        if seller is None:
            raise projects.ActionError(f"Wystawcy faktury (NIP {inv.seller_nip or 'brak'}) nie ma w rejestrze firm.")
        if conn.execute("SELECT 1 FROM app.faktura WHERE projekt_id = %s AND kontrahent_id = %s AND numer = %s",
                        (pid, seller["id"], inv.number)).fetchone():
            raise projects.ActionError(f"Faktura {inv.number} jest już wczytana.")
        now = events.demo_now(conn)
        fid = conn.execute(
            "INSERT INTO app.plik (projekt_id, krok, nazwa, typ_mime, rozmiar, dane, dodal, dodano) "
            "VALUES (%s, %s, %s, 'application/xml', %s, %s, %s, %s) RETURNING id",
            (pid, str(kid), nazwa, len(raw), raw, aktor, now)).fetchone()["id"]
        umowa = (match.contract or {}).get("numer")
        kontrola = {"dopasowana": match.matched, "umowa": umowa, "umowa_id": (match.contract or {}).get("id"),
                    "roznica": None if match.difference is None else str(match.difference),
                    "roznica_proc": None if match.difference_pct is None else str(match.difference_pct),
                    "flagi": list(match.flags)}
        row = inv.faktura_row()
        faktura_id = conn.execute(
            "INSERT INTO app.faktura (projekt_id, kontrahent_id, numer, data, rodzaj, netto, vat, brutto, linie, "
            "kontrola, plik_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (pid, seller["id"], row["numer"], row["data"], "KOR" if row["rodzaj"] == "KOR" else "VAT", row["netto"],
             row["vat"], row["brutto"], Jsonb(row["linie"]), Jsonb(kontrola), fid)).fetchone()["id"]
        events.log_event(conn, pid, "faktura_wczytana", aktor, krok=kid, czas=now, dane={
            "faktura_id": faktura_id, "numer": inv.number, "plik_id": fid, "dopasowana": match.matched, "umowa": umowa})
        projects._touch(conn, s, aktor)
    if match.matched:
        return f"Wczytano fakturę {inv.number}: zgodna z umową {umowa}."
    return f"Wczytano fakturę {inv.number}: niezgodna z umową – sprawdź uwagi."


def set_shared(aktor: str, kid: int, faktura_id: int, dzielona: bool) -> None:
    with db.tx(aktor, "Faktura dzielona z właścicielami") as conn:
        s = projects._lock_step(conn, kid)
        f = conn.execute("SELECT id, numer, dzielona_z_wlascicielami FROM app.faktura "
                         "WHERE id = %s AND projekt_id = %s FOR UPDATE", (faktura_id, s["projekt_id"])).fetchone()
        if f is None:
            raise projects.ActionError("Nie ma takiej faktury w projekcie.")
        if f["dzielona_z_wlascicielami"] == dzielona:
            return
        conn.execute("UPDATE app.faktura SET dzielona_z_wlascicielami = %s WHERE id = %s", (dzielona, faktura_id))
        events.log_event(conn, s["projekt_id"], "faktura_dzielona", aktor, krok=kid,
                         dane={"faktura_id": faktura_id, "numer": f["numer"], "dzielona": dzielona})
        projects._touch(conn, s, aktor)


def notatka_inputs(projekt: Row, f: Row) -> dict[str, Any]:
    k = f["kontrola"] or {}
    roznica = koszt.to_dec(k.get("roznica"))
    brutto = Decimal(f["brutto"]) if f["brutto"] is not None else None
    umowa_brutto = brutto - roznica if brutto is not None and roznica is not None else None
    return {
        "projekt": {"kod": projekt["kod"], "nazwa": projekt["nazwa"], "wspolnota": projekt["wspolnota"]},
        "faktura": {"numer": f["numer"], "data": f["data"].strftime("%d.%m.%Y") if f["data"] else "",
                    "sprzedawca": f["firma"], "nip_sprzedawcy": f["nip"], "kwota_netto": koszt.text_pl(f["netto"]),
                    "kwota_brutto": koszt.text_pl(brutto),
                    "pozycje": [{"opis": ln.get("opis") or "", "ilosc": ln.get("ilosc") or "", "jm": ln.get("jm") or "",
                                 "wartosc_brutto": koszt.text_pl(koszt.line_gross(ln))} for ln in f["linie"] or []]},
        "dopasowanie": {"umowa_numer": k.get("umowa") or "",
                        "wartosc_umowy_brutto": koszt.text_pl(umowa_brutto),
                        "zgodna": bool(k.get("dopasowana")), "odchylenie_proc": k.get("roznica_proc") or "",
                        "uwagi": list(k.get("flagi") or [])},
        "dzielona_z_wlascicielami": bool(f["dzielona_z_wlascicielami"]),
    }



@dataclass
class SplitInputs:
    faktury: list[dict[str, Any]]  # shared with the owners
    koszt_netto: Decimal
    koszt_brutto: Decimal
    udzial: Decimal | None
    lokale: list[dict[str, Any]]

    def rows(self) -> list[money.RozdzielnikLokal]:
        return [money.RozdzielnikLokal(lok["lokal_id"], koszt.accepted_m2(lok), str(lok["numer_lokalu"]), lok["wlasciciel"])
                for lok in self.lokale]


def _split_inputs(conn: Conn, projekt: Row) -> SplitInputs:
    faktury = conn.execute(koszt.INVOICES_SQL.format(extra="AND f.dzielona_z_wlascicielami"), (projekt["id"],)).fetchall()
    udzial = projekt.get("udzial_wlascicieli_proc")
    return SplitInputs(faktury, sum((Decimal(f["netto"] or 0) for f in faktury), Decimal(0)),
                       sum((Decimal(f["brutto"] or 0) for f in faktury), Decimal(0)),
                       None if udzial is None else Decimal(udzial), koszt.lokale_rows(conn, projekt["id"]))


def _latest_split(conn: Conn, pid: int, *, lock: bool = False) -> dict[str, Any] | None:
    return conn.execute("SELECT * FROM app.rozdzielnik WHERE projekt_id = %s ORDER BY id DESC LIMIT 1"
                        + (" FOR UPDATE" if lock else ""), (pid,)).fetchone()


def _stored(conn: Conn, r: Row, fallback_udzial: Decimal | None) -> money.RozdzielnikResult:
    e = conn.execute("SELECT dane FROM app.zdarzenie WHERE projekt_id = %s AND typ = 'rozdzielnik_obliczony' "
                     "AND dane->>'rozdzielnik_id' = %s ORDER BY id DESC LIMIT 1",
                     (r["projekt_id"], str(r["id"]))).fetchone()
    udzial = koszt.to_dec((e["dane"] or {}).get("udzial_proc")) if e else None
    return koszt.stored_result(r, conn.execute(koszt.POZYCJE_SQL, (r["id"],)).fetchall(),
                         udzial if udzial is not None else (fallback_udzial or Decimal(0)))


def compute_split(aktor: str, kid: int) -> tuple[str, money.RozdzielnikResult]:
    """6.2: compute and store a new rozdzielnik ('szkic'); the latest one is the one shown."""
    with db.tx(aktor, "Oblicz rozdzielnik") as conn:
        s = projects._lock_step(conn, kid)
        projekt = koszt.project_row(conn, s["projekt_id"])
        latest = _latest_split(conn, projekt["id"], lock=True)
        if latest is not None and latest["status"] != "szkic":
            raise projects.ActionError("Rozdzielnik jest już zatwierdzony; nie można go przeliczyć.")
        inp = _split_inputs(conn, projekt)
        if not inp.faktury:
            raise projects.ActionError(
                "Brak faktur dzielonych z właścicielami: zaznacz je na liście faktur.")
        if inp.udzial is None:
            raise projects.ActionError("Brak udziału właścicieli w kosztach projektu.")
        wynik = money.compute_rozdzielnik(inp.koszt_brutto, inp.rows(), inp.udzial)
        n = conn.execute("SELECT count(*) AS n FROM app.rozdzielnik WHERE projekt_id = %s",
                         (projekt["id"],)).fetchone()["n"]
        numer = koszt.rozdzielnik_numer(projekt["kod"], n + 1)
        rid = conn.execute(
            "INSERT INTO app.rozdzielnik (projekt_id, numer, status, obliczyl, obliczono, cena_netto, cena_brutto, "
            "suma, cel, roznica_fundusz) VALUES (%s, %s, 'szkic', %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (projekt["id"], numer, aktor, events.demo_now(conn), inp.koszt_netto, inp.koszt_brutto, wynik.suma,
             wynik.cel, wynik.roznica_fundusz)).fetchone()["id"]
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO app.rozdzielnik_pozycja (rozdzielnik_id, lokal_id, m2, kwota_dokladna, kwota) "
                            "VALUES (%s, %s, %s, %s, %s)",
                            [(rid, x.lokal_id, x.m2, x.kwota_dokladna, x.kwota) for x in wynik.rows])
        events.log_event(conn, projekt["id"], "rozdzielnik_obliczony", aktor, krok=kid, dane={
            "rozdzielnik_id": rid, "numer": numer, "udzial_proc": str(inp.udzial),
            "koszt_brutto": str(inp.koszt_brutto),
            "suma": str(wynik.suma), "cel": str(wynik.cel), "roznica_fundusz": str(wynik.roznica_fundusz),
            "faktury": [f["numer"] for f in inp.faktury], "lokale": len(wynik.rows)})
        projects._touch(conn, s, aktor)
    return numer, wynik


def _check_latest(r: Row | None, rozdzielnik_id: int | None) -> Row:
    if r is None:
        raise projects.ActionError("Najpierw oblicz rozdzielnik.")
    if rozdzielnik_id and r["id"] != rozdzielnik_id:
        raise projects.ActionError("Rozdzielnik został przeliczony. Sprawdź nową wersję.")
    return r


def approve_split(aktor: str, kid: int, rozdzielnik_id: int | None) -> str:
    """6.3, four eyes (6.6): raises money.FourEyesError when the approver computed it."""
    with db.tx(aktor, "Zatwierdź rozdzielnik") as conn:
        s = projects._lock_step(conn, kid)
        r = _check_latest(_latest_split(conn, s["projekt_id"], lock=True), rozdzielnik_id)
        if r["status"] != "szkic":
            raise projects.ActionError("Rozdzielnik jest już zatwierdzony.")
        money.check_four_eyes(r["obliczyl"], aktor)
        conn.execute("UPDATE app.rozdzielnik SET status = 'zatwierdzony', zatwierdzil = %s, zatwierdzono = %s "
                     "WHERE id = %s", (aktor, events.demo_now(conn), r["id"]))
        events.log_event(conn, s["projekt_id"], "rozdzielnik_zatwierdzony", aktor, krok=kid,
                         dane={"rozdzielnik_id": r["id"], "numer": r["numer"], "obliczyl": r["obliczyl"]})
        projects._touch(conn, s, aktor)
    return r["numer"]


HANDOVER = "rozdzielnik_ksiegowosc"   # app.wiadomosc.szablon of the email to the accounting office
ACCOUNTING_ROLE = "księgowość"         # crm.kontrahent.typ of the accounting office
ACCOUNTING_SQL = ("SELECT id, nazwa, email, osoba_kontaktowa FROM crm.kontrahent WHERE typ = %s "
                  "AND email IS NOT NULL ORDER BY id LIMIT 1")
Send = Callable[..., mail.Sent]


def _pl_date(value: Any) -> str:
    return value.strftime("%d.%m.%Y") if value else ""


def handover_email(projekt: Row, r: Row, wynik: money.RozdzielnikResult, faktury: list[Row],
                   names: Mapping[str, str], podpis: str) -> tuple[str, str]:
    """(subject, body) of the email to the accounting office. Pure: amounts come from the stored split."""
    lines = [
        "Szanowni Państwo,", "",
        f"przekazujemy zatwierdzony rozdzielnik kosztów nr {r['numer']} – {projekt['nazwa']} ({projekt['wspolnota']}).",
        "", "Faktury (pliki XML z KSeF w załącznikach):",
    ]
    for f in faktury:
        k = f["kontrola"] or {}
        zgodnosc = f"zgodna z umową nr {k['umowa']}" if k.get("dopasowana") and k.get("umowa") else "niezgodna z umową"
        lines.append(f"- {f['numer']} z {_pl_date(f['data'])}, {f['firma']} (NIP {f['nip']}): "
                     f"{koszt.fmt(f['brutto'])} zł brutto – {zgodnosc}; dzielona z właścicielami: "
                     f"{'tak' if f['dzielona_z_wlascicielami'] else 'nie'}.")
    lines += [
        "", "Rozdzielnik (plik XLSX w załączniku):",
        f"- koszt dzielony brutto: {koszt.fmt(wynik.koszt_brutto)} zł; udział właścicieli: "
        f"{koszt.fmt_proc(wynik.udzial_wlascicieli_proc)}% = {koszt.fmt(wynik.cel)} zł;",
        f"- {len(wynik.rows)} lokali według m² przyjętych w protokole odbioru ({koszt.fmt(wynik.m2_razem)} m²); "
        f"suma kwot {koszt.fmt(wynik.suma)} zł, różnica zaokrągleń {koszt.fmt(wynik.roznica_fundusz)} zł "
        "(fundusz remontowy);",
        f"- obliczył(a): {names.get(r['obliczyl'], r['obliczyl'])}, zatwierdził(a): "
        f"{names.get(r['zatwierdzil'], r['zatwierdzil'])} ({_pl_date(r['zatwierdzono'])}).",
        "", "Prosimy o zapłatę faktur i obciążenie właścicieli lokali według rozdzielnika.", "",
        "Z poważaniem", podpis, "", "--", "Dane syntetyczne (demo)",
    ]
    return f"Rozdzielnik {r['numer']} i faktury – {projekt['nazwa']}", "\n".join(lines)


def hand_over_split(aktor: str, kid: int, rozdzielnik_id: int | None, *, send: Send | None = None) -> str:
    """Przekaż do księgowości: email the approved rozdzielnik (XLSX) and the invoices to the accounting
    office, then record it on the step. `send` defaults to app.mail.send (Gmail or the simulated
    mailbox, as Opcje says); the demo seed passes its own to write history without sending."""
    s = step(kid, "rozliczenie")
    with db.connection() as conn:
        r = _check_latest(_latest_split(conn, s["projekt_id"]), rozdzielnik_id)
        if r["status"] == "szkic":
            raise projects.ActionError("Najpierw zatwierdź rozdzielnik.")
        if r["status"] == "wyslany":
            raise projects.ActionError("Rozdzielnik został już przekazany do księgowości.")
        projekt = koszt.project_row(conn, s["projekt_id"])
        office = conn.execute(ACCOUNTING_SQL, (ACCOUNTING_ROLE,)).fetchone()
        if office is None:
            raise projects.ActionError("Brak księgowości w rejestrze firm (Dane).")
        faktury = conn.execute(koszt.INVOICES_SQL.format(extra=""), (s["projekt_id"],)).fetchall()
        invoice_files = conn.execute("SELECT id, nazwa, typ_mime, dane FROM app.plik WHERE id = ANY(%s) ORDER BY id",
                                     ([f["plik_id"] for f in faktury if f["plik_id"]],)).fetchall()
        wynik = _stored(conn, r, projekt["udzial_wlascicieli_proc"])
    xlsx_name, xlsx_data = xlsx(kid)
    attachments = [(xlsx_name, koszt.XLSX_MIME, xlsx_data)] + [
        (f["nazwa"], f["typ_mime"] or "application/xml", bytes(f["dane"])) for f in invoice_files]
    names = projects.names_by_login()
    temat, tresc = handover_email(projekt, r, wynik, faktury, names, names.get(aktor, aktor))
    adresat = {drafts.NAME: office["nazwa"], drafts.ROLE: ACCOUNTING_ROLE}
    sent = (send or mail.send)(drafts.header_address(office["email"], adresat), temat, tresc,
                               attachments=attachments)   # mail.send checks the allowlist first
    file_names = [name for name, _, _ in attachments]

    with db.tx(aktor, "Przekaż do księgowości") as conn:
        s = projects._lock_step(conn, kid)
        latest = _latest_split(conn, s["projekt_id"], lock=True)
        if latest is None or latest["id"] != r["id"] or latest["status"] != "zatwierdzony":
            raise projects.ActionError("Rozdzielnik zmienił się w trakcie wysyłki. Sprawdź go ponownie.")
        now = events.demo_now(conn)
        xlsx_id = conn.execute(
            "INSERT INTO app.plik (projekt_id, krok, nazwa, opis, typ_mime, rozmiar, dane, dodal, dodano) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (s["projekt_id"], str(kid), xlsx_name, f"Przekazano do księgowości: {office['nazwa']}",
             koszt.XLSX_MIME, len(xlsx_data), xlsx_data, aktor, now)).fetchone()["id"]
        wid = conn.execute(
            "INSERT INTO app.wiadomosc (projekt_id, krok, szablon, kanal, do_adres, temat, tresc_wyslana, zalaczniki, "
            "status, tryb, utworzyl, przekazal, utworzono, przekazano) "
            "VALUES (%s, %s, %s, 'email', %s, %s, %s, %s, 'przekazana', %s, %s, %s, %s, %s) RETURNING id",
            (s["projekt_id"], str(kid), HANDOVER, office["email"], temat, tresc,
             Jsonb({"kontrahenci": [office["id"]], "pliki": [xlsx_id] + [f["id"] for f in invoice_files],
                    "nazwy_plikow": file_names, "rozdzielnik_id": r["id"], "message_id": sent.message_id}),
             sent.channel, aktor, aktor, now, now)).fetchone()["id"]
        conn.execute("UPDATE app.rozdzielnik SET status = 'wyslany' WHERE id = %s", (r["id"],))
        events.log_event(conn, s["projekt_id"], "rozdzielnik_wyslany", aktor, krok=kid, czas=now, dane={
            "rozdzielnik_id": r["id"], "numer": r["numer"], "wiadomosc_id": wid, "do": office["nazwa"],
            "adres": office["email"], "pliki": file_names, "kanal": sent.channel})
        projects._touch(conn, s, aktor)
    via = " – skrzynka demo, bez sieci" if sent.channel == mail.CHANNEL_DEMO else ""
    return (f"Rozdzielnik {r['numer']} przekazany do księgowości ({office['nazwa']}): "
            f"{', '.join(file_names)}{via}.")


def handover(pid: int) -> dict[str, Any] | None:
    """The last hand-over to accounting in the project: when, to whom, which files, which channel."""
    w = db.row("SELECT w.przekazano, w.do_adres, w.temat, w.tryb, w.zalaczniki, w.przekazal, w.krok "
               "FROM app.wiadomosc w WHERE w.projekt_id = %s AND w.szablon = %s AND w.status = 'przekazana' "
               "ORDER BY w.id DESC LIMIT 1", (pid, HANDOVER))
    if w is None:
        return None
    z = w["zalaczniki"] or {}
    office = drafts.named(w["do_adres"])
    return {"kiedy": w["przekazano"], "do": office[0]["nazwa"] if office and office[0]["nazwa"] else w["do_adres"],
            "adres": w["do_adres"], "pliki": list(zip(z.get("pliki") or [], z.get("nazwy_plikow") or [], strict=False)),
            "temat": w["temat"], "kanal": w["tryb"], "kto": projects.names_by_login().get(w["przekazal"], w["przekazal"]),
            "krok": w["krok"]}


def set_owner_share(aktor: str, kid: int, text: str) -> Decimal:
    value = koszt.to_dec(text)
    if value is None or not 0 <= value <= 100:
        raise projects.ActionError("Udział właścicieli: wpisz liczbę od 0 do 100.")
    value = value.quantize(koszt.GROSZ, rounding=ROUND_HALF_UP)
    with db.tx(aktor, "Udział właścicieli") as conn:
        s = projects._lock_step(conn, kid)
        old = conn.execute("SELECT udzial_wlascicieli_proc AS u FROM app.projekt WHERE id = %s FOR UPDATE",
                           (s["projekt_id"],)).fetchone()["u"]
        conn.execute("UPDATE app.projekt SET udzial_wlascicieli_proc = %s WHERE id = %s", (value, s["projekt_id"]))
        events.log_event(conn, s["projekt_id"], "projekt_edytowany", aktor, krok=kid,
                         dane={"pole": "udzial_wlascicieli_proc", "przed": None if old is None else str(old),
                               "po": str(value)})
        projects._touch(conn, s, aktor)
    return value


@register("rozliczenie")
def context(projekt: dict[str, Any], krok: dict[str, Any], cfg: Any, user: dict[str, Any]) -> dict[str, Any]:
    faktury = db.rows(koszt.INVOICES_SQL.format(extra=""), (projekt["id"],))
    with db.connection() as conn:
        inp = _split_inputs(conn, projekt)
        r = _latest_split(conn, projekt["id"])
        wynik = _stored(conn, r, inp.udzial) if r else None
    names = projects.names_by_login()
    ctx: dict[str, Any] = {
        "faktury": [_invoice_view(f) for f in faktury], "koszt_brutto": koszt.fmt(inp.koszt_brutto),
        "udzial": koszt.fmt_proc(inp.udzial) if inp.udzial is not None else None,
        "m2_przyjete": koszt.fmt(sum((koszt.accepted_m2(lok) for lok in inp.lokale), Decimal(0))),
        "liczba_lokali": len(inp.lokale), "dzielone": len(inp.faktury),
        "mozna_obliczyc": r is None or r["status"] == "szkic", "r": None,
    }
    if r is not None and wynik is not None:
        ctx["r"] = {
            "id": r["id"], "numer": r["numer"], "status_kod": r["status"], "status": koszt.ROZDZIELNIK_STATUS[r["status"]],
            "wiersze": [{"numer": x.label, "wlasciciel": x.wlasciciel, "m2": koszt.fmt(x.m2),
                         "udzial": koszt.fmt(x.udzial * 100), "kwota": koszt.fmt(x.kwota)} for x in wynik.rows],
            "m2": koszt.fmt(wynik.m2_razem), "suma": koszt.fmt(wynik.suma), "roznica": koszt.fmt(wynik.roznica_fundusz),
            "cel": koszt.fmt(wynik.cel), "koszt": koszt.fmt(wynik.koszt_brutto),
            "udzial": koszt.fmt_proc(wynik.udzial_wlascicieli_proc),
            "obliczyl": names.get(r["obliczyl"], r["obliczyl"]), "obliczono": r["obliczono"],
            "zatwierdzil": names.get(r["zatwierdzil"], r["zatwierdzil"]) if r["zatwierdzil"] else None,
            "zatwierdzono": r["zatwierdzono"], "wyjatki": koszt.exceptions(inp.faktury, inp.lokale),
        }
        if r["status"] == "wyslany":
            ctx["przekazano"] = handover(projekt["id"])
    return ctx


def xlsx(kid: int) -> tuple[str, bytes]:
    """(file name, bytes) of the approved rozdzielnik."""
    s = step(kid, "rozliczenie")
    with db.connection() as conn:
        projekt = koszt.project_row(conn, s["projekt_id"])
        r = _latest_split(conn, s["projekt_id"])
        if r is None or r["status"] not in ("zatwierdzony", "wyslany"):
            raise projects.ActionError("Plik XLSX jest dostępny po zatwierdzeniu rozdzielnika.")
        wynik = _stored(conn, r, projekt["udzial_wlascicieli_proc"])
    names = projects.names_by_login()
    data = docs_out.rozdzielnik_xlsx(wynik, obliczyl=names.get(r["obliczyl"], r["obliczyl"]),
                                     zatwierdzil=names.get(r["zatwierdzil"], r["zatwierdzil"]),
                                     data=r["zatwierdzono"], numer=r["numer"])
    return f"Rozdzielnik_{r['numer'].replace('/', '_')}.xlsx", data


# --- routes ----------------------------------------------------------------------------------

@router.post("/bloki/{kid}/rozliczenie/faktura")
async def faktura(request: Request, user: CurrentUser, kid: int, plik: UploadFile) -> Response:
    s = step(kid, "rozliczenie")
    raw = await plik.read()

    def go() -> str:
        try:
            return load_invoice(user["login"], kid, plik.filename or "faktura.xml", raw)
        except ksef.InvoiceError as e:
            raise projects.ActionError(str(e)) from None
    return run(request, s, go)


@router.post("/bloki/{kid}/rozliczenie/dzielona")
def dzielona(request: Request, user: CurrentUser, kid: int, faktura_id: Annotated[int, Form()],
             dzielona: Annotated[str, Form()] = "") -> Response:
    s = step(kid, "rozliczenie")
    return run(request, s, lambda: set_shared(user["login"], kid, faktura_id, bool(dzielona)))


@router.post("/bloki/{kid}/rozliczenie/oblicz")
def oblicz(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "rozliczenie")

    def go() -> str:
        numer, wynik = compute_split(user["login"], kid)
        return (f"Obliczono rozdzielnik {numer}: {koszt.fmt(wynik.suma)} zł, różnica zaokrągleń "
                f"{koszt.fmt(wynik.roznica_fundusz)} zł.")
    return run(request, s, go)


@router.post("/bloki/{kid}/rozliczenie/zatwierdz")
def zatwierdz(request: Request, user: CurrentUser, kid: int,
              rozdzielnik_id: Annotated[int | None, Form()] = None) -> Response:
    s = step(kid, "rozliczenie")
    return run(request, s, lambda: f"Zatwierdzono rozdzielnik {approve_split(user['login'], kid, rozdzielnik_id)}.")


@router.get("/bloki/{kid}/rozliczenie/xlsx")
def pobierz_xlsx(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "rozliczenie")
    try:
        name, data = xlsx(kid)
    except (projects.ActionError, money.MoneyError) as e:
        flash(request, str(e))
        return back(s)
    return Response(data, media_type=koszt.XLSX_MIME, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/bloki/{kid}/rozliczenie/przekaz")
def przekaz(request: Request, user: CurrentUser, kid: int,
            rozdzielnik_id: Annotated[int | None, Form()] = None) -> Response:
    s = step(kid, "rozliczenie")
    return run(request, s, lambda: hand_over_split(user["login"], kid, rozdzielnik_id))


@router.post("/bloki/{kid}/rozliczenie/udzial")
def udzial(request: Request, user: CurrentUser, kid: int, udzial: Annotated[str, Form()] = "") -> Response:
    s = step(kid, "rozliczenie")
    return run(request, s, lambda: f"Udział właścicieli: {koszt.fmt_proc(set_owner_share(user['login'], kid, udzial))}%.")
