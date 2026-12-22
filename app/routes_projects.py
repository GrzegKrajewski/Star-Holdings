"""Routes for the board, new projects and the project view (APP_SPEC 5.2, 5.3)."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from urllib.parse import quote

from app import bloki, db, presets, projects
from app.bloki import rozliczenie
from app.web import CurrentUser, flash, page, partial, redirect

router = APIRouter()


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if value.strip() else None
    except ValueError:
        return None


def _project_url(pid: int, krok: int | None = None, edycja: bool = False, extra: str = "") -> str:
    q = [f"krok={krok}"] if krok else []
    if edycja:
        q.append("edycja=1")
    if extra:
        q.append(extra)
    return f"/projekty/{pid}" + ("?" + "&".join(q) if q else "")


# --- board and new project -----------------------------------------------------------------

@router.get("/projekty", response_class=HTMLResponse)
def board(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "board.html", user, "projekty", kolumny=projects.board())


@router.get("/projekty/nowy", response_class=HTMLResponse)
def new_form(request: Request, user: CurrentUser) -> HTMLResponse:
    return page(request, "project_new.html", user, "projekty",
                wspolnoty=db.rows("SELECT id, nazwa FROM crm.wspolnota ORDER BY nazwa"),
                uzytkownicy=projects.users(), presety=list(presets.presets().values()), wlasny=presets.WLASNY)


@router.get("/projekty/nowy/budynki", response_class=HTMLResponse)
def new_buildings(request: Request, user: CurrentUser, wspolnota_id: int = 0) -> HTMLResponse:
    rows = db.rows("SELECT id, ulica || ' ' || numer AS adres FROM crm.budynek WHERE wspolnota_id = %s ORDER BY id",
                   (wspolnota_id,))
    return partial(request, "_budynki.html", budynki=rows)


@router.get("/projekty/nowy/piony", response_class=HTMLResponse)
def new_piony(request: Request, user: CurrentUser, budynek_id: int = 0) -> HTMLResponse:
    rows = db.rows(
        "SELECT l.pion, count(*) AS lokale, count(*) FILTER (WHERE l.liczba_balkonow > 0) AS z_balkonem "
        "FROM crm.lokal l JOIN crm.klatka k ON k.id = l.klatka_id WHERE k.budynek_id = %s "
        "GROUP BY l.pion ORDER BY l.pion", (budynek_id,))
    return partial(request, "_piony.html", piony=rows)


@router.post("/projekty/nowy")
def create(
    request: Request, user: CurrentUser,
    wspolnota_id: Annotated[int, Form()] = 0, budynek_id: Annotated[int, Form()] = 0,
    piony: Annotated[list[int] | None, Form()] = None, wlasciciel_id: Annotated[int, Form()] = 0,
    start_plan: Annotated[str, Form()] = "", szablon: Annotated[str, Form()] = "",
    cala_wspolnota: Annotated[str, Form()] = "",
) -> Response:
    try:
        pid = projects.create_project(user["login"], wspolnota_id=wspolnota_id, budynek_id=budynek_id,
                                      piony=piony or [], owner_id=wlasciciel_id or user["id"],
                                      start_plan=_date(start_plan), szablon=szablon,
                                      cala_wspolnota=bool(cala_wspolnota))
    except projects.ActionError as e:
        flash(request, str(e))
        return redirect("/projekty/nowy")
    return redirect(f"/projekty/{pid}")


# --- project view and project actions -------------------------------------------------------

@router.get("/projekty/{pid}", response_class=HTMLResponse)
def view(request: Request, user: CurrentUser, pid: int, etap: int | None = None, krok: int | None = None,
         edycja: int = 0, nowy_wlasciciel: int | None = None) -> HTMLResponse:
    data = projects.project_view(pid, etap, krok)
    if data is None:
        raise HTTPException(404, "Nie ma takiego projektu.")
    users = projects.users()
    user_names = {u["id"]: u["imie_nazwisko"] for u in users}
    question = None
    if nowy_wlasciciel and nowy_wlasciciel in user_names and nowy_wlasciciel != data["projekt"]["wlasciciel_id"]:
        _, n = projects.owner_change_steps(pid)
        tail = "kroku, który ma" if n == 1 else "krokach, które mają"
        question = {"id": nowy_wlasciciel, "imie": user_names[nowy_wlasciciel],
                    "tekst": f"Zmienić właściciela także w {n} {tail} dotychczasowego właściciela?"}
    names = projects.names_by_login()
    historia = [{**e, "opis": projects.describe(e, names, user_names), "kto": names.get(e["aktor"], e["aktor"])}
                for e in data["szczegoly"].get("historia", [])]
    blocks = bloki.context_for(data["projekt"], data["krok"], user) if data["krok"] else []
    # the step the accounting office does (e.g. 6.3 Zapłać faktury) shows what it received
    ksiegowosc = rozliczenie.handover(pid) if data["krok"] and data["krok"].get("kto") == "księgowość" else None
    return page(request, "project.html", user, "projekty", **data, uzytkownicy=users, imiona=user_names,
                autorzy=names, historia=historia, edycja=bool(edycja), pytanie=question, bloki=blocks,
                ksiegowosc=ksiegowosc,
                opcje_blokow={"do": presets.RECIPIENTS, "ai": presets.AI_ACTIONS, "odpowiedzi": presets.REPLIES,
                              "kolumny": presets.COLUMNS, "pola": presets.FIELD_TYPES},
                mozna_dodac_wykonawce=any(s["tor"] == projects.TRACK for e in data["etapy"] for s in e["kroki"]))


@router.post("/projekty/{pid}/wlasciciel")
def project_owner(request: Request, user: CurrentUser, pid: int, wlasciciel_id: Annotated[int, Form()],
                  decyzja: Annotated[str, Form()] = "") -> Response:
    current, n = projects.owner_change_steps(pid)
    if wlasciciel_id == current:
        return redirect(_project_url(pid))
    if n > 0 and decyzja not in ("tak", "nie"):
        return redirect(_project_url(pid, extra=f"nowy_wlasciciel={wlasciciel_id}"))
    changed = projects.change_project_owner(user["login"], pid, wlasciciel_id, also_steps=decyzja == "tak")
    flash(request, f"Zmieniono właściciela projektu i kroków: {changed}." if decyzja == "tak"
          else "Zmieniono właściciela projektu.")
    return redirect(_project_url(pid))


@router.post("/projekty/{pid}/zablokuj")
def project_block(request: Request, user: CurrentUser, pid: int, powod: Annotated[str, Form()] = "") -> Response:
    try:
        projects.block(user["login"], pid, powod)
    except projects.ActionError as e:
        flash(request, str(e))
    return redirect(_project_url(pid))


@router.post("/projekty/{pid}/odblokuj")
def project_unblock(user: CurrentUser, pid: int) -> Response:
    projects.unblock(user["login"], pid)
    return redirect(_project_url(pid))


@router.post("/projekty/{pid}/kroki")
async def step_add(request: Request, user: CurrentUser, pid: int) -> Response:
    """Dodaj krok: the card (name, goal, how-to, track, optional) and a minimal block config."""
    f = await request.form()
    etap_nr = int(str(f.get("etap_nr") or 0) or 0)
    po_kroku = str(f.get("po_kroku") or "")
    try:
        bloki_cfg = presets.blocks_from_form({**{k: f.get(k) for k in ("pola", "email_do", "szkic_ai", "odpowiedzi",
                                                                       "podpis_osobiscie", "rozliczenie")},
                                              "kolumny": f.getlist("kolumny")})
        kid = projects.add_step(user["login"], pid, etap_nr, str(f.get("nazwa") or ""),
                                po_kroku=int(po_kroku) if po_kroku.isdigit() else None, tor=str(f.get("tor") or ""),
                                opcjonalny=bool(f.get("opcjonalny")), bloki=bloki_cfg, opis=str(f.get("opis") or ""),
                                wskazowki=str(f.get("wskazowki") or "").splitlines())
    except (projects.ActionError, presets.PresetError) as e:
        flash(request, str(e))
        return redirect(f"/projekty/{pid}?etap={etap_nr}&edycja=1")
    return redirect(_project_url(pid, kid, edycja=True))


@router.post("/projekty/{pid}/wykonawca")
def contractor_add(request: Request, user: CurrentUser, pid: int) -> Response:
    """Dodaj wykonawcę: copy the Wykonawca track as Wykonawca B, C, …"""
    try:
        tor = projects.add_contractor(user["login"], pid)
        flash(request, f"Dodano tor {tor}: kroki skopiowane z toru Wykonawca.")
    except projects.ActionError as e:
        flash(request, str(e))
    return redirect(_project_url(pid))


# --- step actions ----------------------------------------------------------------------------

# Declared before the generic step action, which would otherwise match /plik.
@router.post("/kroki/{kid}/plik")
async def step_file(request: Request, user: CurrentUser, kid: int, plik: UploadFile) -> Response:
    data = await plik.read()
    step = db.row("SELECT projekt_id FROM app.krok_projektu WHERE id = %s", (kid,))
    if step is None:
        raise HTTPException(404, "Nie ma takiego kroku.")
    try:
        projects.add_file(user["login"], kid, plik.filename or "plik", plik.content_type or "", data)
    except projects.ActionError as e:
        flash(request, str(e))
    return redirect(_project_url(step["projekt_id"], kid))


@router.post("/kroki/{kid}/{akcja}")
def step_action(
    request: Request, user: CurrentUser, kid: int, akcja: str,
    komentarz: Annotated[str, Form()] = "", powod: Annotated[str, Form()] = "",
    tresc: Annotated[str, Form()] = "", wlasciciel_id: Annotated[int, Form()] = 0,
    termin: Annotated[str, Form()] = "", edycja: Annotated[str, Form()] = "",
    nazwa: Annotated[str, Form()] = "", opis: Annotated[str, Form()] = "",
    wskazowki: Annotated[str, Form()] = "",
) -> Response:
    actions = {
        "rozpocznij": lambda: projects.start_step(user["login"], kid),
        "zakoncz": lambda: projects.finish_step(user["login"], kid, komentarz),
        "pomin": lambda: projects.skip_step(user["login"], kid, powod),
        "cofnij": lambda: projects.undo_step(user["login"], kid),
        "wlasciciel": lambda: projects.set_step_owner(user["login"], kid, wlasciciel_id),
        "termin": lambda: projects.set_step_due(user["login"], kid, _date(termin)),
        "komentarz": lambda: projects.add_comment(user["login"], kid, tresc),
        "usun": lambda: projects.delete_step(user["login"], kid),
        "opcjonalny": lambda: projects.toggle_optional(user["login"], kid),
        "zmien": lambda: projects.edit_step(user["login"], kid, nazwa, opis, wskazowki.splitlines()),
    }
    if akcja not in actions:
        raise HTTPException(404)
    step = db.row("SELECT projekt_id FROM app.krok_projektu WHERE id = %s", (kid,))
    if step is None:
        raise HTTPException(404, "Nie ma takiego kroku.")
    try:
        actions[akcja]()
    except projects.ActionError as e:
        flash(request, str(e))
    keep = kid if akcja != "usun" else None
    return redirect(_project_url(step["projekt_id"], keep, edycja=bool(edycja)))


@router.get("/pliki/{fid}")
def file_download(user: CurrentUser, fid: int) -> Response:
    f = projects.get_file(fid)
    if f is None:
        raise HTTPException(404, "Nie ma takiego pliku.")
    return Response(bytes(f["dane"]), media_type=f["typ_mime"],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f['nazwa'])}"})
