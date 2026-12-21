"""AI drafts (APP_SPEC 4, 8.2; P9): a draft is an app.wiadomosc row with status 'szkic'.

Nothing is sent, saved or charged without a person's click. Sending marks the row 'przekazana'
(mode 'smtp'), logs `email_wyslany` on the project and step, records the person's outcome for an
AI draft (accepted/edited/rejected: the edit rate) and starts the step if it had not started.
Placeholders such as {imie_nazwisko} or {adres} are filled here, after the AI call.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from psycopg.types.json import Jsonb

from app import db, events, mail, projects
from app.ai import client as ai

GENERIC = {"imie_nazwisko": "Szanowni Państwo", "adres": "", "numer_lokalu": "", "firma": "",
           "osoba_kontaktowa": "Szanowni Państwo", "podpis": "Administrator"}

Recipient = tuple[str, dict[str, str]]          # (email, placeholder values for that recipient)
Attachment = tuple[str, str, bytes]             # (filename, mime, bytes)


def fill(text: str, values: dict[str, str] | None = None) -> str:
    """Replace {key} placeholders; unknown braces are left alone."""
    out = text or ""
    for key, value in {**GENERIC, **(values or {})}.items():
        out = out.replace("{" + key + "}", value)
    return out


def create(aktor: str, *, projekt_id: int, krok_id: int | None, akcja: str, temat: str, tresc: str,
           result: ai.AIResult | None = None, kanal: str = "email", dodatki: dict[str, Any] | None = None) -> int:
    """Store a draft. `result` is the AI result it came from (None for a plain template)."""
    meta: dict[str, Any] = {**(dodatki or {})}
    if result is not None:
        meta["ai"] = {"ok": result.ok, "model": result.model, "z_pamieci": result.from_cache,
                      "zapasowy": result.fallback_used, "komunikat": result.message}
    with db.tx(aktor, "Szkic") as conn:
        wid = conn.execute(
            "INSERT INTO app.wiadomosc (projekt_id, krok, szablon, kanal, temat, tresc_szkic, zalaczniki, status, "
            "utworzyl, utworzono) VALUES (%s, %s, %s, %s, %s, %s, %s, 'szkic', %s, %s) RETURNING id",
            (projekt_id, None if krok_id is None else str(krok_id), akcja, kanal, temat, tresc, Jsonb(meta),
             aktor, events.demo_now(conn))).fetchone()["id"]
        zrodlo = events.AI if result is not None and result.ok else events.CZLOWIEK
        events.log_event(conn, projekt_id, "szkic_utworzony", aktor, krok=krok_id,
                         dane={"wiadomosc_id": wid, "akcja": akcja}, zrodlo=zrodlo)
        if krok_id is not None:
            step = conn.execute("SELECT id, projekt_id, status FROM app.krok_projektu WHERE id = %s", (krok_id,)).fetchone()
            if step is not None:
                projects._touch(conn, step, aktor)
    return wid


def latest(krok_id: int, akcja: str | None = None, *, status: str = "szkic") -> dict[str, Any] | None:
    sql = "SELECT * FROM app.wiadomosc WHERE krok = %s AND status = %s"
    params: list[Any] = [str(krok_id), status]
    if akcja:
        sql += " AND szablon = %s"
        params.append(akcja)
    return db.row(sql + " ORDER BY id DESC LIMIT 1", tuple(params))


def sent(krok_id: int, akcja: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM app.wiadomosc WHERE krok = %s AND status = 'przekazana'"
    params: list[Any] = [str(krok_id)]
    if akcja:
        sql += " AND szablon = %s"
        params.append(akcja)
    return db.rows(sql + " ORDER BY przekazano DESC, id DESC", tuple(params))


def _outcome(conn: Any, draft: dict[str, Any], outcome: str, aktor: str) -> None:
    if (draft.get("zalaczniki") or {}).get("ai", {}).get("ok"):
        ai.record_outcome(conn, draft["projekt_id"], int(draft["krok"]) if draft["krok"] else None,
                          draft["szablon"], outcome, aktor)


def _load(conn: Any, wid: int) -> dict[str, Any]:
    d = conn.execute("SELECT * FROM app.wiadomosc WHERE id = %s FOR UPDATE", (wid,)).fetchone()
    if d is None or d["status"] != "szkic":
        raise projects.ActionError("Ten szkic został już wysłany albo odrzucony.")
    return d


def send(aktor: str, wid: int, *, temat: str, tresc: str, recipients: Sequence[Recipient],
         bcc_mode: bool = False, attachments: Iterable[Attachment] = ()) -> int:
    """Send the draft by email. One message per recipient (personalised), or one message with
    every recipient in BCC (bcc_mode, generic placeholders). Raises mail.RecipientRefused,
    mail.MailNotConfigured or projects.ActionError; the caller shows the message."""
    if not recipients:
        raise projects.ActionError("Brak adresatów z adresem e-mail.")
    files = list(attachments)
    for address, _ in recipients:        # check everything before the first message leaves
        if not mail.allowed(address):
            raise mail.RecipientRefused(address)
    with db.connection() as conn:
        _load(conn, wid)                 # fail early if already sent
        who = conn.execute("SELECT imie_nazwisko FROM app.uzytkownik WHERE login = %s", (aktor,)).fetchone()
    sign = {"podpis": who["imie_nazwisko"] if who else GENERIC["podpis"]}
    if bcc_mode:
        mail.send([mail_from()], fill(temat, sign), fill(tresc, sign), bcc=[a for a, _ in recipients], attachments=files)
    else:
        for address, values in recipients:
            mail.send([address], fill(temat, {**sign, **values}), fill(tresc, {**sign, **values}), attachments=files)
    with db.tx(aktor, "Wyślij") as conn:
        d = _load(conn, wid)
        edited = (tresc or "").strip() != (d["tresc_szkic"] or "").strip() or (temat or "") != (d["temat"] or "")
        conn.execute(
            "UPDATE app.wiadomosc SET status = 'przekazana', tryb = 'smtp', temat = %s, tresc_wyslana = %s, "
            "do_adres = %s, przekazal = %s, przekazano = %s, edytowano = %s WHERE id = %s",
            (temat, tresc, ", ".join(a for a, _ in recipients), aktor, events.demo_now(conn), edited, wid))
        events.log_event(conn, d["projekt_id"], "email_wyslany", aktor, krok=d["krok"],
                         dane={"wiadomosc_id": wid, "adresaci": len(recipients), "akcja": d["szablon"]})
        _outcome(conn, d, "edited" if edited else "accepted", aktor)
    return wid


def save(aktor: str, wid: int, *, temat: str, tresc: str) -> int:
    """Zapisz: keep a non-email draft (e.g. stairwell text) as accepted, without sending."""
    with db.tx(aktor, "Zapisz szkic") as conn:
        d = _load(conn, wid)
        edited = (tresc or "").strip() != (d["tresc_szkic"] or "").strip()
        conn.execute("UPDATE app.wiadomosc SET status = 'zapisana', temat = %s, tresc_wyslana = %s, przekazal = %s, "
                     "przekazano = %s, edytowano = %s WHERE id = %s",
                     (temat, tresc, aktor, events.demo_now(conn), edited, wid))
        events.log_event(conn, d["projekt_id"], "szkic_zapisany", aktor, krok=d["krok"], dane={"wiadomosc_id": wid})
        _outcome(conn, d, "edited" if edited else "accepted", aktor)
    return wid


def reject(aktor: str, wid: int) -> int:
    with db.tx(aktor, "Odrzuć szkic") as conn:
        d = _load(conn, wid)
        conn.execute("UPDATE app.wiadomosc SET status = 'anulowana' WHERE id = %s", (wid,))
        events.log_event(conn, d["projekt_id"], "szkic_odrzucony", aktor, krok=d["krok"], dane={"wiadomosc_id": wid})
        _outcome(conn, d, "rejected", aktor)
    return wid


def mail_from() -> str:
    return mail.status()["address"] or ""


def zarzad_recipients(wspolnota_id: int) -> list[Recipient]:
    rows = db.rows("SELECT imie, nazwisko, email FROM crm.v_zarzad WHERE wspolnota_id = %s AND email IS NOT NULL "
                   "ORDER BY funkcja DESC, nazwisko", (wspolnota_id,))
    return [(r["email"], {"imie_nazwisko": f"{r['imie']} {r['nazwisko']}"}) for r in rows]
