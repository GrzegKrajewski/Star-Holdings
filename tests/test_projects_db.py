"""Acceptance checks 3-11 (APP_SPEC 13) against the database. RUN_DB_TESTS=1; resets the demo data."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import db, events, presets, projects
from app.main import app

pytestmark = pytest.mark.db


def user_id(login: str) -> int:
    return db.row("SELECT id FROM app.uzytkownik WHERE login = %s", (login,))["id"]


def new_project(szablon: str = "remont_balkonow_z_inspektorem", owner: str = "bolek") -> int:
    return projects.create_project(owner, wspolnota_id=1, budynek_id=1, piony=[3, 4, 5],
                                   owner_id=user_id(owner), start_plan=None, szablon=szablon)


def steps(pid: int) -> list[dict]:
    return db.rows("SELECT * FROM app.krok_projektu WHERE projekt_id = %s AND usunieto IS NULL "
                   "ORDER BY etap_nr, kolejnosc", (pid,))


def step(pid: int, nazwa_part: str) -> dict:
    return next(s for s in steps(pid) if nazwa_part in s["nazwa"])


def column_of(pid: int) -> str:
    return next(name for name, cards in projects.board().items() for c in cards if c["id"] == pid)


def events_of(kid: int, typ: str) -> list[dict]:
    return db.rows("SELECT * FROM app.zdarzenie WHERE krok = %s AND typ = %s ORDER BY id", (str(kid), typ))


@pytest.fixture
def client(seeded) -> TestClient:
    c = TestClient(app)
    assert c.post("/login", data={"login": "Bolek", "haslo": "123"}, follow_redirects=False).status_code == 303
    return c


# Check 3
@pytest.mark.parametrize("preset_id", list(presets.presets()))
def test_project_from_each_preset_gets_its_steps_and_owner(seeded, preset_id: str) -> None:
    pid = new_project(preset_id)
    st = steps(pid)
    assert len(st) == len(presets.get(preset_id).kroki)
    assert {s["wlasciciel_id"] for s in st} == {user_id("bolek")}
    lokale = db.row("SELECT count(*) FILTER (WHERE dotyczy) AS n FROM app.projekt_lokal WHERE projekt_id = %s", (pid,))
    assert lokale["n"] == 15


# Check 4
def test_owner_change_asks_and_tak_changes_only_the_old_owners_steps(seeded, client: TestClient) -> None:
    pid = new_project()
    first = steps(pid)[0]
    projects.set_step_owner("bolek", first["id"], user_id("lolek"))
    r = client.post(f"/projekty/{pid}/wlasciciel", data={"wlasciciel_id": user_id("admin")}, follow_redirects=True)
    assert "Zmienić właściciela także w 25 krokach, które mają dotychczasowego właściciela?" in r.text
    client.post(f"/projekty/{pid}/wlasciciel", data={"wlasciciel_id": user_id("admin"), "decyzja": "tak"})
    owners = [s["wlasciciel_id"] for s in steps(pid)]
    assert owners.count(user_id("admin")) == 25 and owners.count(user_id("lolek")) == 1
    assert db.row("SELECT wlasciciel_id FROM app.projekt WHERE id = %s", (pid,))["wlasciciel_id"] == user_id("admin")


# Check 5
def test_kanban_column_follows_the_steps_and_the_demo_clock(seeded) -> None:
    pid = new_project("remont_balkonow_bez_inspektora")
    assert column_of(pid) == "Nie rozpoczęte"
    projects.add_comment("bolek", steps(pid)[0]["id"], "Zarząd potwierdził e-mailem.")
    assert column_of(pid) == "W toku"
    with db.connection() as conn:
        today = events.demo_today(conn)
    try:
        with db.tx("test", "zegar demo") as conn:
            conn.execute("UPDATE app.ustawienia SET wartosc = %s WHERE klucz = 'zegar_demo'",
                         ((today + timedelta(days=6)).isoformat(),))
        card = next(c for c in projects.board()["Zablokowane"] if c["id"] == pid)
        assert card["uwaga"] == "brak ruchu 6 dni"
        for s in steps(pid):
            if s["opcjonalny"]:
                projects.skip_step("bolek", s["id"], "Nie dotyczy tego projektu")
            else:
                projects.finish_step("bolek", s["id"])
        assert column_of(pid) == "Zakończone"
    finally:
        with db.tx("test", "zegar demo") as conn:
            conn.execute("UPDATE app.ustawienia SET wartosc = %s WHERE klucz = 'zegar_demo'", (today.isoformat(),))


# Check 6
def test_only_the_selected_stage_shows_its_steps(seeded, client: TestClient) -> None:
    pid = new_project()
    html = client.get(f"/projekty/{pid}?etap=2").text
    assert html.count('<ul class="kroki">') == 1
    assert "Zakres i koszt z rejestru" in html and "Wyślij zapytania ofertowe" not in html
    assert 'class="pill nie_rozpoczety"' in html and 'class="chip nie_rozpoczety"' in html


# Check 7
def test_finish_with_comment_is_logged_and_undo_reopens(seeded) -> None:
    pid = new_project()
    kid = steps(pid)[0]["id"]
    projects.finish_step("bolek", kid, "Uchwała nr 7/2027 dołączona")
    ev = events_of(kid, "krok_zakonczony")
    assert ev and ev[-1]["dane"]["komentarz"] == "Uchwała nr 7/2027 dołączona"
    projects.undo_step("bolek", kid)
    assert step(pid, "Zatwierdź remont")["status"] == "w_toku"
    assert events_of(kid, "krok_cofniety")


# Check 8
def test_inspector_track_finishes_while_contractor_track_is_open(seeded) -> None:
    pid = new_project()
    inspector = step(pid, "Odbierz i podsumuj oferty – inspektor")
    projects.finish_step("bolek", inspector["id"])
    assert step(pid, "Odbierz i podsumuj oferty – inspektor")["status"] == "zakonczony"
    assert step(pid, "Wyślij zapytania ofertowe – wykonawca")["status"] == "nie_rozpoczety"


# Check 9
def test_only_optional_steps_skip_and_only_with_a_reason(seeded) -> None:
    pid = new_project()
    optional = step(pid, "Uzgodnij rozbieżności")
    required = step(pid, "Zakres i koszt")
    with pytest.raises(projects.ActionError, match="powód"):
        projects.skip_step("bolek", optional["id"], "  ")
    projects.skip_step("bolek", optional["id"], "Metraże zgodne z rejestrem")
    assert step(pid, "Uzgodnij rozbieżności")["status"] == "pominiety"
    with pytest.raises(projects.ActionError, match="opcjonalny"):
        projects.skip_step("bolek", required["id"], "Bez powodu")


# Check 10
def test_add_and_delete_are_logged_and_a_started_step_cannot_be_deleted(seeded) -> None:
    pid = new_project()
    anchor = step(pid, "Zakres i koszt")
    kid = projects.add_step("bolek", pid, 2, "Wizja lokalna z zarządem", po_kroku=anchor["id"], tor="Wykonawca")
    names = [s["nazwa"] for s in steps(pid) if s["etap_nr"] == 2]
    assert names.index("Wizja lokalna z zarządem") == names.index(anchor["nazwa"]) + 1
    assert events_of(kid, "krok_dodany")
    projects.delete_step("bolek", kid)
    assert events_of(kid, "krok_usuniety")
    assert db.row("SELECT usunieto FROM app.krok_projektu WHERE id = %s", (kid,))["usunieto"] is not None
    started = steps(pid)[0]
    projects.start_step("bolek", started["id"])
    with pytest.raises(projects.ActionError, match="Rozpoczętego"):
        projects.delete_step("bolek", started["id"])


# Check 11
def test_uploaded_pdf_downloads_as_the_same_file(seeded, client: TestClient) -> None:
    pid = new_project()
    kid = steps(pid)[0]["id"]
    pdf = b"%PDF-1.4\n% Dane syntetyczne \xe2\x80\x93 test\n" + bytes(range(256)) + b"\n%%EOF\n"
    r = client.post(f"/kroki/{kid}/plik", files={"plik": ("uchwała 7-2027.pdf", pdf, "application/pdf")},
                    follow_redirects=False)
    assert r.status_code == 303
    fid = db.row("SELECT id FROM app.plik WHERE krok = %s ORDER BY id DESC", (str(kid),))["id"]
    down = client.get(f"/pliki/{fid}")
    assert down.status_code == 200 and down.content == pdf
    assert step(pid, "Zatwierdź remont")["status"] == "w_toku"   # a file counts as the first action


def test_new_project_form_and_board_render(seeded, client: TestClient) -> None:
    assert "Nowy projekt" in client.get("/projekty").text
    form = client.get("/projekty/nowy").text
    assert "Remont balkonów – z inspektorem" in form and "Własny" in form
    assert "Lipowa 14" in client.get("/projekty/nowy/budynki?wspolnota_id=1").text
    assert "Pion 5" in client.get("/projekty/nowy/piony?budynek_id=1").text
    r = client.post("/projekty/nowy", data={"wspolnota_id": 1, "budynek_id": 1, "piony": [3, 4, 5],
                                            "szablon": "wlasny", "wlasciciel_id": user_id("bolek")},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/projekty/")


def test_added_step_gets_the_chosen_kind_and_its_panel(seeded, client: TestClient) -> None:
    pid = new_project()
    r = client.post(f"/projekty/{pid}/kroki", data={"etap_nr": 4, "nazwa": "Drugie ogłoszenie", "rodzaj": "komunikat:ogloszenie",
                                                   "opis": "Po zmianie terminu", "wskazowki": "Sprawdź daty\nWymień piony"},
                    follow_redirects=False)
    kid = int(r.headers["location"].split("krok=")[1].split("&")[0])
    s = db.row("SELECT typ, akcja_ai, opis, wskazowki FROM app.krok_projektu WHERE id = %s", (kid,))
    assert (s["typ"], s["akcja_ai"], s["opis"]) == ("komunikat", "ogloszenie", "Po zmianie terminu")
    assert s["wskazowki"] == ["Sprawdź daty", "Wymień piony"]
    assert "/panel/komunikat/" in client.get(f"/projekty/{pid}?krok={kid}").text


def test_editing_a_step_changes_name_opis_and_wskazowki_and_logs_before_after(seeded, client: TestClient) -> None:
    pid = new_project()
    s = step(pid, "Zatwierdź remont")
    r = client.post(f"/kroki/{s['id']}/zmien", data={"edycja": "1", "nazwa": "Zgoda zarządu na remont",
                                                    "opis": s["opis"] or "", "wskazowki": "Dołącz uchwałę\n\nWpisz numer"},
                    follow_redirects=False)
    assert r.status_code == 303
    after = db.row("SELECT nazwa, opis, wskazowki FROM app.krok_projektu WHERE id = %s", (s["id"],))
    assert after["nazwa"] == "Zgoda zarządu na remont" and after["wskazowki"] == ["Dołącz uchwałę", "Wpisz numer"]
    assert after["opis"] == s["opis"]
    ev = events_of(s["id"], "krok_zmieniony")
    assert len(ev) == 1 and set(ev[0]["dane"]["zmiany"]) == {"nazwa", "wskazowki"}
    assert ev[0]["dane"]["zmiany"]["nazwa"] == {"z": s["nazwa"], "na": "Zgoda zarządu na remont"}
    html = client.get(f"/projekty/{pid}?krok={s['id']}").text
    assert f"Krok zmieniony: nazwa „{s['nazwa']}” → „Zgoda zarządu na remont”, jak to zrobić" in html
    projects.edit_step("bolek", s["id"], "Zgoda zarządu na remont", s["opis"] or "", ["Dołącz uchwałę", "Wpisz numer"])
    assert len(events_of(s["id"], "krok_zmieniony")) == 1   # nothing changed, nothing logged
    with pytest.raises(projects.ActionError, match="nazwę"):
        projects.edit_step("bolek", s["id"], "  ")


def test_optional_steps_are_marked_in_the_list_and_the_header(seeded, client: TestClient) -> None:
    pid = new_project()
    optional = step(pid, "Uzgodnij rozbieżności")
    html = client.get(f"/projekty/{pid}?krok={optional['id']}").text
    assert 'class="wybrany opcjonalny"' in html
    assert html.count('<span class="pill opcjonalny">Opcjonalny</span>') >= 2   # list row and step header
    required = step(pid, "Zakres i koszt")
    html = client.get(f"/projekty/{pid}?krok={required['id']}").text
    header = html.split('<div class="panel-naglowek">')[1].split("</div>")[0]
    assert "Opcjonalny" not in header
