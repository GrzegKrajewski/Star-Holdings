"""Block `lista_lokali`: one table of the project's lokale with the columns the template names.

Columns: m2_rejestr (register m², with the piony picker), koszt (from the chosen offer; offer m² that
differ from the register are flagged; Potwierdź zakres i koszt), m2_umowa (m² agreed with the board,
with their source), gotowosc (ready / obstacle / refusal, channel, date), m2_przyjete (accepted at
odbiór), glos (for / against / abstain, with channel and date; totals weighted by the lokal's udział). Code computes every
total (Decimal). One Zapisz saves the editable columns of every row in one transaction; each change
is logged.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from psycopg.types.json import Jsonb
from starlette.datastructures import FormData

from app import db, events, projects
from app.bloki import koszt, register, run, step
from app.web import CurrentUser

router = APIRouter()

EDITABLE = ("m2_umowa", "gotowosc", "m2_przyjete", "glos")
NIE_SPRAWDZONO = "nie sprawdzono"
STATUSY = (NIE_SPRAWDZONO, "gotowy", "przeszkoda", "odmowa")
KANALY = (("email", "e-mail"), ("telefon", "telefon"), ("whatsapp", "WhatsApp"),
          ("osobiscie", "osobiście"), ("inny", "inny"))
DOT = {"gotowy": "zakonczony", "przeszkoda": "zablokowany", "odmowa": "zablokowany",
       "za": "zakonczony", "przeciw": "zablokowany", "wstrzymuje": "w_toku"}
PODSUMOWANIE = (("gotowy", "gotowy"), (NIE_SPRAWDZONO, "bez odpowiedzi"), ("przeszkoda", "przeszkoda"),
                ("odmowa", "odmowa"))
GLOSY = (("za", "za"), ("przeciw", "przeciw"), ("wstrzymuje", "wstrzymuje się"))
GLOS_KANALY = (("email", "e-mail"), ("karta", "karta"), ("osobiscie", "osobiście"), ("inny", "inny"))

LOKALE_SQL = """
    SELECT lokal_id, numer_lokalu, klatka, pion, pietro, wlasciciel, email, telefon, m2_ewidencja, m2_umowa,
           m2_umowa_zrodlo, m2_obmiar, gotowosc, gotowosc_opis, gotowosc_kanal, gotowosc_data, glos, udzial,
           glos_kanal, glos_data
    FROM app.v_lokal_projektu
    WHERE projekt_id = %s AND dotyczy
    ORDER BY pion, pietro, numer_lokalu, lokal_id
"""


# --- pure ----------------------------------------------------------------------------------

def vote_totals(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Votes weighted by udział (Decimal, half-up to 0.01 %). Adopted when "za" holds more than half of
    the udziały of every lokal in the project (art. 23 ustawy o własności lokali)."""
    total = sum((Decimal(r["udzial"] or 0) for r in rows), Decimal(0))

    def pct(part: Decimal) -> Decimal:
        return (part / total * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if total else Decimal(0)

    out: dict[str, Any] = {"lokale": len(rows)}
    for key in ("za", "przeciw", "wstrzymuje", None):
        mine = [r for r in rows if r["glos"] == key]
        out[key or "brak"] = {"n": len(mine), "proc": pct(sum((Decimal(r["udzial"] or 0) for r in mine), Decimal(0)))}
    za = sum((Decimal(r["udzial"] or 0) for r in rows if r["glos"] == "za"), Decimal(0))
    out["podjeta"] = bool(total) and za * 2 > total
    return out


# --- context -------------------------------------------------------------------------------

def _scope(conn: Any, pid: int, rows: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, koszt.Scope]:
    oferta = koszt.chosen_offer(conn, pid, inspector=False)
    return oferta, koszt.compute_scope(rows, (oferta["dane"] or {}) if oferta else None,
                                       no_offer="Brak wybranej oferty wykonawcy.")


@register("lista_lokali")
def context(projekt: dict[str, Any], krok: dict[str, Any], cfg: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    kol = cfg["kolumny"]
    pid = projekt["id"]
    names = projects.names_by_login()
    with db.connection() as conn:
        rows = conn.execute(LOKALE_SQL, (pid,)).fetchall()
        today = events.demo_today(conn)
        ctx: dict[str, Any] = {"kolumny": kol, "edycja": any(c in EDITABLE for c in kol), "dzis": today,
                               "statusy": STATUSY, "kanaly": KANALY, "glosy": GLOSY, "glos_kanaly": GLOS_KANALY}
        need_scope = any(c in kol for c in ("koszt", "m2_umowa"))
        oferta, scope = _scope(conn, pid, rows) if need_scope else (None, None)
        if "m2_rejestr" in kol and (projekt.get("zakres") or {}).get("poziom") == "pion":
            wybrane = set(koszt.piony_of(projekt))
            ctx["piony_budynku"] = [{**r, "wybrany": r["pion"] in wybrane}
                                    for r in conn.execute(koszt.PIONY_SQL, (projekt["budynek_id"],)).fetchall()]
        if "koszt" in kol:
            potwierdzono = koszt.last_event(conn, krok["id"], "zakres_potwierdzony")
            ctx.update(oferta={"firma": oferta["firma"], "cena_m2": koszt.fmt(scope.terms.cena_m2) if scope.terms else ""}
                       if oferta else None,
                       koszt=koszt.cost_view(scope.koszt) if scope.koszt else None, koszt_blad=scope.blad,
                       porownanie=koszt.comparison(scope, rows), potwierdzono=koszt.who(names, potwierdzono))
    flagged = scope.flagged if scope else set()
    cena = scope.terms.cena_m2 if scope and scope.terms else None
    view = []
    for r in rows:
        umowa = koszt.contracted_m2(r)
        przyjete = koszt.accepted_m2(r)
        view.append({**r, "flaga": r["pion"] in flagged, "dot": DOT.get(r["gotowosc"], ""), "dot_glos": DOT.get(r["glos"] or "", ""),
                     "m2_ewidencja_txt": koszt.fmt(r["m2_ewidencja"]), "m2_umowa_txt": koszt.fmt(umowa),
                     "m2_umowa_input": koszt.m2_input(umowa), "m2_przyjete_input": koszt.m2_input(przyjete),
                     "zrodlo": (r["m2_umowa_zrodlo"] or "umowa") if r["m2_umowa"] is not None else "rejestr",
                     "rozne": r["m2_obmiar"] is not None and Decimal(r["m2_obmiar"]) != umowa,
                     "koszt_txt": koszt.fmt((umowa * cena).quantize(koszt.GROSZ, rounding=ROUND_HALF_UP)) if cena else "",
                     "udzial_txt": koszt.fmt(Decimal(r["udzial"] or 0) * 100, 4)})
    ctx["lokale"] = view
    sumy = {"m2_ewidencja": koszt.fmt(sum((Decimal(r["m2_ewidencja"] or 0) for r in rows), Decimal(0))),
            "m2_umowa": koszt.fmt(sum((koszt.contracted_m2(r) for r in rows), Decimal(0))),
            "m2_przyjete": koszt.fmt(sum((koszt.accepted_m2(r) for r in rows), Decimal(0))),
            "rozne": sum(1 for v in view if v["rozne"])}
    ctx["sumy"] = sumy
    if "gotowosc" in kol:
        counts = Counter(r["gotowosc"] for r in rows)
        ctx["podsumowanie"] = [{"etykieta": label, "n": counts.get(st, 0), "dot": DOT.get(st, "")}
                               for st, label in PODSUMOWANIE]
    if "glos" in kol:
        ctx["glosowanie"] = vote_totals(rows)
    return ctx


# --- writes --------------------------------------------------------------------------------

def _date(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip()) if text and text.strip() else None
    except ValueError:
        return None


def save(aktor: str, kid: int, form: FormData) -> str:
    """Save the editable columns of every row (fields named <column>_<lokal_id>). Logs what changed."""
    with db.tx(aktor, "Lista lokali") as conn:
        s = projects._lock_step(conn, kid)
        kol = [c for c in ((s["bloki"] or {}).get("lista_lokali") or {}).get("kolumny", []) if c in EDITABLE]
        pid, today = s["projekt_id"], events.demo_today(conn)
        rows = conn.execute(LOKALE_SQL, (pid,)).fetchall()
        flagged = _scope(conn, pid, rows)[1].flagged if "m2_umowa" in kol else set()
        settled, accepted_diff, accepted_changed, changes = [], [], 0, 0
        zrodlo = f"uzgodnione z zarządem, {today:%d.%m.%Y}"
        for r in rows:
            lid, nr = r["lokal_id"], str(r["numer_lokalu"])
            sets: dict[str, Any] = {}
            if "m2_umowa" in kol and f"m2_umowa_{lid}" in form:
                m2 = koszt.parse_m2(str(form[f"m2_umowa_{lid}"]), nr)
                # a flagged pion is agreed even at the register's value; elsewhere only a change counts
                if (r["m2_umowa"] is None and (r["pion"] in flagged or m2 != koszt.contracted_m2(r))) or \
                        (r["m2_umowa"] is not None and Decimal(r["m2_umowa"]) != m2):
                    sets.update(m2_umowa=m2, m2_umowa_zrodlo=zrodlo)
                    settled.append({"lokal": r["numer_lokalu"], "m2": str(m2), "m2_ewidencja": str(r["m2_ewidencja"])})
            if "m2_przyjete" in kol and f"m2_przyjete_{lid}" in form:
                m2 = koszt.parse_m2(str(form[f"m2_przyjete_{lid}"]), nr)
                if r["m2_obmiar"] is None or Decimal(r["m2_obmiar"]) != m2:
                    sets["m2_obmiar"] = m2
                    accepted_changed += 1
                if m2 != sets.get("m2_umowa", koszt.contracted_m2(r)):
                    accepted_diff.append(r["numer_lokalu"])
            if "gotowosc" in kol and f"gotowosc_{lid}" in form:
                status = str(form[f"gotowosc_{lid}"])
                kanal = str(form.get(f"kanal_{lid}") or "")
                if status not in STATUSY or (kanal and kanal not in dict(KANALY)):
                    raise projects.ActionError(f"Lokal {nr}: nieznany status albo kanał.")
                answered = status != NIE_SPRAWDZONO
                new = (status, (kanal or None) if answered else None,
                       (_date(str(form.get(f"data_{lid}") or "")) or today) if answered else None,
                       str(form.get(f"opis_{lid}") or "").strip() or None)
                if new != (r["gotowosc"], r["gotowosc_kanal"], r["gotowosc_data"], r["gotowosc_opis"]):
                    sets.update(gotowosc=new[0], gotowosc_kanal=new[1], gotowosc_data=new[2], gotowosc_opis=new[3])
                    events.log_event(conn, pid, "gotowosc_zmieniona", aktor, krok=kid,
                                     dane={"lokal": r["numer_lokalu"], "lokal_id": lid, "z": r["gotowosc"], "na": status,
                                           "kanal": new[1], "data": new[2].isoformat() if new[2] else None})
            if "glos" in kol and f"glos_{lid}" in form:
                glos = str(form[f"glos_{lid}"]) or None
                kanal = str(form.get(f"glos_kanal_{lid}", r["glos_kanal"] or "") or "")
                if glos not in (None, "za", "przeciw", "wstrzymuje") or (kanal and kanal not in dict(GLOS_KANALY)):
                    raise projects.ActionError(f"Lokal {nr}: nieznany głos albo kanał.")
                kiedy = _date(str(form.get(f"glos_data_{lid}") or "")) or \
                    (r["glos_data"] if glos == r["glos"] else None) or today
                new = (glos, (kanal or None) if glos else None, kiedy if glos else None)
                if new != (r["glos"], r["glos_kanal"], r["glos_data"]):
                    sets.update(glos=new[0], glos_kanal=new[1], glos_data=new[2])
                    events.log_event(conn, pid, "glos_zapisany", aktor, krok=kid,
                                     dane={"lokal": r["numer_lokalu"], "lokal_id": lid, "z": r["glos"], "na": glos,
                                           "kanal": new[1], "data": new[2].isoformat() if new[2] else None})
            if sets:  # column names come from the code above, never from the form
                conn.execute("UPDATE app.projekt_lokal SET " + ", ".join(f"{k} = %s" for k in sets)
                             + " WHERE projekt_id = %s AND lokal_id = %s", (*sets.values(), pid, lid))
                changes += 1
        if settled:
            events.log_event(conn, pid, "m2_uzgodnione", aktor, krok=kid, dane={"lokale": settled, "zrodlo": zrodlo})
        if "m2_przyjete" in kol and rows:
            events.log_event(conn, pid, "odbior_zapisany", aktor, krok=kid,
                             dane={"rozne": accepted_diff, "lokale": len(rows), "zmienione": accepted_changed})
        if changes or "m2_przyjete" in kol:
            projects._touch(conn, s, aktor)
    if not changes:
        return "Bez zmian."
    tail = f" Inne niż w umowie: lokal {', '.join(map(str, accepted_diff))}." if accepted_diff else ""
    return f"Zapisano zmiany w {changes} lok.{tail}"


def save_piony(aktor: str, kid: int, piony: Sequence[int]) -> str:
    """Picking piony (check 16): new piony's lokale come from the register with their m²; lokale of
    removed piony get dotyczy = false (never deleted)."""
    new = sorted(set(piony))
    if not new:
        raise projects.ActionError("Wybierz co najmniej jeden pion.")
    with db.tx(aktor, "Piony projektu") as conn:
        s = projects._lock_step(conn, kid)
        p = conn.execute("SELECT id, nazwa, budynek_id, zakres FROM app.projekt WHERE id = %s FOR UPDATE",
                         (s["projekt_id"],)).fetchone()
        known = {r["pion"] for r in conn.execute(koszt.PIONY_SQL, (p["budynek_id"],)).fetchall()}
        if not set(new) <= known:
            raise projects.ActionError("Wybrane piony nie należą do budynku.")
        old = koszt.piony_of(p)
        if old == new:
            return "Piony bez zmian."
        added, removed = sorted(set(new) - set(old)), sorted(set(old) - set(new))
        nazwa = p["nazwa"]
        if old and nazwa.endswith(projects.piony_text(old)):
            nazwa = nazwa[: -len(projects.piony_text(old))] + projects.piony_text(new)
        conn.execute("UPDATE app.projekt SET zakres = %s, nazwa = %s WHERE id = %s",
                     (Jsonb({**(p["zakres"] or {}), "poziom": "pion", "wartosci": new}), nazwa, p["id"]))
        if added:
            conn.execute(
                "INSERT INTO app.projekt_lokal AS pl (projekt_id, lokal_id, dotyczy, m2_ewidencja, gotowosc) "
                "SELECT %s, l.id, l.liczba_balkonow > 0, l.powierzchnia_balkonow_m2, "
                "       CASE WHEN l.liczba_balkonow > 0 THEN 'nie sprawdzono' ELSE 'nie dotyczy' END "
                "FROM crm.lokal l JOIN crm.klatka k ON k.id = l.klatka_id WHERE k.budynek_id = %s AND l.pion = ANY(%s) "
                "ON CONFLICT (projekt_id, lokal_id) DO UPDATE SET dotyczy = EXCLUDED.dotyczy, "
                "  m2_ewidencja = EXCLUDED.m2_ewidencja, "
                "  gotowosc = CASE WHEN EXCLUDED.dotyczy AND pl.gotowosc = 'nie dotyczy' THEN 'nie sprawdzono' "
                "                  ELSE pl.gotowosc END",
                (p["id"], p["budynek_id"], added))
        if removed:
            conn.execute("UPDATE app.projekt_lokal pl SET dotyczy = false FROM crm.lokal l "
                         "WHERE l.id = pl.lokal_id AND pl.projekt_id = %s AND l.pion = ANY(%s) AND pl.dotyczy",
                         (p["id"], removed))
        events.log_event(conn, p["id"], "zakres_zmieniony", aktor, krok=kid,
                         dane={"piony_przed": old, "piony": new, "dodane": added, "usuniete": removed})
        projects._touch(conn, s, aktor)
    return "Zapisano piony. Lokale i m² pobrano z rejestru."


def confirm_scope(aktor: str, kid: int) -> str:
    with db.tx(aktor, "Potwierdź zakres i koszt") as conn:
        s = projects._lock_step(conn, kid)
        rows = koszt.lokale_rows(conn, s["projekt_id"])
        oferta, scope = _scope(conn, s["projekt_id"], rows)
        if scope.koszt is None or oferta is None:
            raise projects.ActionError(scope.blad or "Brak kosztu do potwierdzenia.")
        k = scope.koszt
        events.log_event(conn, s["projekt_id"], "zakres_potwierdzony", aktor, krok=kid, dane={
            "piony": sorted(scope.ewidencja), "lokale": len(rows), "m2": str(k.m2_razem), "oferta_id": oferta["id"],
            "firma": oferta["firma"], "cena_m2": str(k.cena_m2_netto), "stawka_vat": str(k.stawka_vat),
            "netto": str(k.netto), "vat": str(k.vat), "brutto": str(k.brutto), "rozbieznosci": sorted(scope.flagged)})
        projects._touch(conn, s, aktor)
    return f"Zakres i koszt potwierdzone: {koszt.fmt(k.brutto)} zł brutto."


# --- routes ----------------------------------------------------------------------------------

@router.post("/bloki/{kid}/lista")
async def lista_zapisz(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "lista_lokali")
    form = await request.form()
    return run(request, s, lambda: save(user["login"], kid, form))


@router.post("/bloki/{kid}/lista/piony")
async def lista_piony(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "lista_lokali")
    form = await request.form()
    piony = [int(x) for x in form.getlist("piony") if str(x).isdigit()]
    return run(request, s, lambda: save_piony(user["login"], kid, piony))


@router.post("/bloki/{kid}/lista/potwierdz")
def lista_potwierdz(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "lista_lokali")
    return run(request, s, lambda: confirm_scope(user["login"], kid))

