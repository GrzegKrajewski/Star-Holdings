"""Block `pola`: a few named fields saved on the step (krok_projektu.dane).

Types: tekst, liczba, procent, kwota (Decimal, never float), data, oferta (pick one of the track's
offers; saving it marks that offer chosen). A few keys also fill the project's own columns, so the
rest of the app (cost split, notices) reads them: the resolution, the owners' share, the budget and
the start date.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from psycopg.types.json import Jsonb
from starlette.datastructures import FormData

from app import db, events, projects
from app.bloki import koszt, oferty, register, run, step
from app.web import CurrentUser

router = APIRouter()

# field key -> app.projekt column it also fills
PROJECT_COLUMNS = {"uchwala_nr": "uchwala_nr", "uchwala_data": "uchwala_data",
                   "udzial_wlascicieli": "udzial_wlascicieli_proc", "budzet_netto": "budzet_plan",
                   "data_startu": "start_plan"}


def parse(typ: str, text: str, label: str) -> Any:
    """A form value -> the stored value (str for JSON; Decimal as text). Raises ActionError in Polish."""
    t = (text or "").strip()
    if not t:
        return None
    if typ in ("liczba", "kwota"):
        value = koszt.to_dec(t)
        if value is None:
            raise projects.ActionError(f"{label}: wpisz liczbę.")
        return str(value.quantize(koszt.GROSZ) if typ == "kwota" else value)
    if typ == "procent":
        return str(oferty.parse_percent(t))
    if typ == "data":
        try:
            return date.fromisoformat(t).isoformat()
        except ValueError:
            raise projects.ActionError(f"{label}: niepoprawna data.") from None
    if typ == "oferta":
        if not t.isdigit():
            raise projects.ActionError(f"{label}: wybierz ofertę.")
        return int(t)
    return t


def show(typ: str, value: Any) -> str:
    """The stored value as an input value ('85000,00', '50', '2027-05-06')."""
    if value is None:
        return ""
    if typ in ("liczba", "kwota", "procent"):
        return format(Decimal(str(value)).normalize() if typ != "kwota" else Decimal(str(value)), "f").replace(".", ",")
    return str(value.isoformat() if isinstance(value, date) else value)


@register("pola")
def context(projekt: dict[str, Any], krok: dict[str, Any], cfg: list[dict[str, Any]], user: dict[str, Any]) -> dict[str, Any]:
    dane = krok.get("dane") or {}
    offers = None
    fields = []
    for f in cfg:
        value = dane.get(f["klucz"])
        if value is None and f["klucz"] in PROJECT_COLUMNS:
            value = projekt.get(PROJECT_COLUMNS[f["klucz"]])
        item = {**f, "wartosc": show(f["typ"], value)}
        if f["typ"] == "oferta":
            if offers is None:
                cmp = oferty.compare_offers(oferty.project_offers(projekt["id"], krok.get("tor")), {})
                offers = oferty.comparison_view(cmp)["oferty"]
            item["oferty"] = offers
            item["wartosc"] = next((str(o["id"]) for o in offers if o["wybrana"]), item["wartosc"])
        fields.append(item)
    return {"pola": fields}


def save(aktor: str, kid: int, form: FormData) -> str:
    """Save every field of the step; log the labels that changed and fill the project's columns."""
    with db.tx(aktor, "Pola kroku") as conn:
        s = projects._lock_step(conn, kid)
        cfg = (s["bloki"] or {}).get("pola") or []
        dane = dict(s["dane"] or {})
        changed, project_cols = [], {}
        for f in cfg:
            value = parse(f["typ"], str(form.get(f["klucz"]) or ""), f["etykieta"])
            if f["typ"] == "oferta" and value is not None:
                oferty.choose_offer_in(conn, s, value, aktor)
            if dane.get(f["klucz"]) != value:
                dane[f["klucz"]] = value
                changed.append(f["etykieta"])
            if f["klucz"] in PROJECT_COLUMNS:
                project_cols[PROJECT_COLUMNS[f["klucz"]]] = value
        if not changed:
            return "Bez zmian."
        conn.execute("UPDATE app.krok_projektu SET dane = %s WHERE id = %s", (Jsonb(dane), kid))
        for col, value in project_cols.items():  # column names come from PROJECT_COLUMNS, not the form
            conn.execute(f"UPDATE app.projekt SET {col} = %s WHERE id = %s", (value, s["projekt_id"]))
        events.log_event(conn, s["projekt_id"], "pola_zapisane", aktor, krok=kid, dane={"pola": changed})
        projects._touch(conn, s, aktor)
    return "Zapisano: " + ", ".join(changed) + "."


@router.post("/bloki/{kid}/pola")
async def pola_zapisz(request: Request, user: CurrentUser, kid: int) -> Response:
    s = step(kid, "pola")
    form = await request.form()
    return run(request, s, lambda: save(user["login"], kid, form))

