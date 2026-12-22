"""Email through one demo Gmail account (APP_SPEC 9): SMTP send, IMAP fetch, the recipient allowlist.

Every recipient (To and Bcc) must fullmatch ALLOWED_EMAIL_PATTERN before any connection is made;
an empty or broken pattern allows nobody. Never weaken this check (CLAUDE.md).

Some hosts (Render's free tier) block outgoing SMTP on both 465 and 587. Every demo recipient is a
plus-address of the demo mailbox itself, so in that case the very same message is delivered by IMAP
APPEND into the demo INBOX. The send result says which channel delivered it ("smtp" or "imap").

Opcje can switch on the simulated mailbox (app.ustawienia.tryb_poczty = "demo"; Resetuj demo does
this). Then Wyślij records the message as sent with no network call (channel "demo"), and
Sprawdź skrzynkę receives, from local files, the replies the demo script expects: the three
contractor offers of demo/inject_offers.py. The allowlist applies in both modes. Real Gmail stays
the default.
"""

from __future__ import annotations

import hashlib
import imaplib
import re
import smtplib
import ssl
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from email import policy
from email.header import decode_header, make_header
from email.headerregistry import Address
from email.message import EmailMessage, Message
from email.parser import BytesParser
from email.utils import formatdate, getaddresses, make_msgid, parseaddr
from html.parser import HTMLParser
from typing import Any, NamedTuple

import psycopg

from app import config, db
from app.config import env, log
from app.events import demo_now, log_event, setting

SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 465
SMTP_STARTTLS_PORT = 587   # fallback when a host blocks port 465
IMAP_HOST, IMAP_PORT = "imap.gmail.com", 993
TIMEOUT_S = 30

Attachment = tuple[str, str, bytes]   # (filename, mime type, content)

CHANNEL_SMTP, CHANNEL_IMAP, CHANNEL_DEMO = "smtp", "imap", "demo"
_last_channel: str | None = None      # the channel of the last delivery in this process (Opcje)

MODE_SETTING = "tryb_poczty"          # app.ustawienia key, set in Opcje and by Resetuj demo
MODE_GMAIL, MODE_DEMO = "gmail", "demo"
MODES = {MODE_GMAIL: "Gmail (SMTP i IMAP)", MODE_DEMO: "Skrzynka demo (bez sieci)"}
DEMO_ROUND_SETTING = "skrzynka_demo_runda"   # each round delivers the demo replies once


class Sent(NamedTuple):
    """What send() returns: the Message-ID and the channel ("smtp", "imap", or "demo": recorded, not sent)."""

    message_id: str
    channel: str


class RecipientRefused(ValueError):
    """A recipient does not match ALLOWED_EMAIL_PATTERN; nothing was sent."""

    def __init__(self, address: str) -> None:
        self.address = address
        super().__init__(
            f"Adres „{address}” nie jest dozwolony (ALLOWED_EMAIL_PATTERN). Wiadomość nie została wysłana."
        )


class MailNotConfigured(RuntimeError):
    """GMAIL_ADDRESS or GMAIL_APP_PASSWORD is missing."""


# ---------------------------------------------------------------- allowlist

def allowed(address: str) -> bool:
    """True only if the bare address fullmatches ALLOWED_EMAIL_PATTERN. Empty or invalid pattern: False."""
    pattern = env("ALLOWED_EMAIL_PATTERN")
    if not pattern or not address or any(c in address for c in "\r\n"):
        return False
    try:
        return re.fullmatch(pattern, address.strip()) is not None
    except re.error:
        log.error("ALLOWED_EMAIL_PATTERN is not a valid regular expression; every recipient is refused.")
        return False


def _checked(recipients: str | Iterable[str]) -> list[str]:
    """Bare addresses from 'a@x', 'Name <a@x>' or 'a@x, b@y'; raises RecipientRefused on the first bad one."""
    items = [recipients] if isinstance(recipients, str) else list(recipients)
    out: list[str] = []
    for item in items:
        if not item or not item.strip():
            continue
        if any(c in item for c in "\r\n"):
            raise RecipientRefused(item.replace("\r", " ").replace("\n", " ").strip())
        parsed = getaddresses([item])
        if not parsed or any(not addr or "@" not in addr for _name, addr in parsed):
            raise RecipientRefused(item.strip())
        for _name, addr in parsed:
            if not allowed(addr):
                raise RecipientRefused(addr)
            out.append(addr)
    return out


def _credentials() -> tuple[str, str]:
    address, password = env("GMAIL_ADDRESS"), env("GMAIL_APP_PASSWORD").replace(" ", "")
    if not address or not password:
        raise MailNotConfigured(
            "Brak GMAIL_ADDRESS lub GMAIL_APP_PASSWORD: uzupełnij plik .env albo zmienne w Render."
        )
    return address, password


# ---------------------------------------------------------------- mode

def mode() -> str:
    """Opcje's tryb_poczty: "demo" (the simulated mailbox) or "gmail". Without a database: "gmail"."""
    try:
        with db.connection() as conn:
            value = setting(conn, MODE_SETTING, MODE_GMAIL)
    except (db.DatabaseUnavailable, psycopg.Error) as e:
        log.info("tryb_poczty not read from the database (%s); using Gmail", e)
        return MODE_GMAIL
    return value if value in MODES else MODE_GMAIL


# ---------------------------------------------------------------- send

def send(
    to: str | Iterable[str],
    subject: str,
    body: str,
    *,
    bcc: str | Iterable[str] = (),
    attachments: Iterable[Attachment] = (),
) -> Sent:
    """Send one plain-text UTF-8 email; returns its Message-ID and the delivering channel.

    Every recipient is checked before connecting: one bad address refuses the whole message.
    Bcc addresses go only into the SMTP envelope, never into a header. Recipients may carry a
    display name ("Zarząd WM Lipowa 14 <a@x>"); it is kept in the To header.
    In the simulated mailbox (mode "demo") the checked message is built but nothing is sent.
    """
    to_list, bcc_list = _checked(to), _checked(bcc)
    if not to_list and not bcc_list:
        raise ValueError("Brak adresata: wiadomość nie została wysłana.")
    simulated = mode() == MODE_DEMO
    sender, password = (config.demo_inbox(), "") if simulated else _credentials()

    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = sender
    msg["To"] = _to_header(to) if to_list else "undisclosed-recipients:;"
    msg["Subject"] = " ".join(subject.split())
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2] or None)
    msg.set_content(body, charset="utf-8")
    for filename, mime, data in attachments:
        maintype, _, subtype = (mime or "application/octet-stream").partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream", filename=filename)

    global _last_channel
    channel = CHANNEL_DEMO if simulated else _deliver(msg, sender, password, to_list + bcc_list)
    _last_channel = channel
    log.info("Email %s delivered by %s to %d recipient(s).", msg["Message-ID"], channel,
             len(to_list) + len(bcc_list))
    return Sent(str(msg["Message-ID"]), channel)


def _to_header(to: str | Iterable[str]) -> tuple[Address, ...]:
    """The To header entries, display names kept ("Name <a@x>"); call only after _checked(to)."""
    items = [to] if isinstance(to, str) else list(to)
    return tuple(Address(display_name=name, addr_spec=addr)
                 for name, addr in getaddresses([i for i in items if i and i.strip()]))


def _deliver(msg: EmailMessage, sender: str, password: str, recipients: list[str]) -> str:
    """Deliver and return the channel. SMTP over SSL on 465; if the connection itself fails (some
    hosts block 465), STARTTLS on 587; if both fail with a network error and every recipient is
    the demo mailbox, IMAP APPEND into its INBOX. Gmail's answers (login, refused recipient) are
    raised as they are, without a retry or a fallback."""
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(),
                              timeout=TIMEOUT_S) as smtp:
            smtp.login(sender, password)
            smtp.send_message(msg, from_addr=sender, to_addrs=recipients)
        return CHANNEL_SMTP
    except smtplib.SMTPException:      # an answer from Gmail: no point trying another port
        raise
    except OSError as first:           # no connection on 465
        try:
            with smtplib.SMTP(SMTP_HOST, SMTP_STARTTLS_PORT, timeout=TIMEOUT_S) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                smtp.login(sender, password)
                smtp.send_message(msg, from_addr=sender, to_addrs=recipients)
            return CHANNEL_SMTP
        except smtplib.SMTPException:
            raise
        except OSError as second:
            smtp_error = (f"serwer SMTP niedostępny (port {SMTP_PORT}: {first}; "
                          f"port {SMTP_STARTTLS_PORT}: {second})")
            if not _all_in_demo_mailbox(sender, recipients):
                raise OSError(smtp_error) from second
    log.warning("SMTP unreachable on %d and %d; delivering by IMAP APPEND to the demo INBOX.",
                SMTP_PORT, SMTP_STARTTLS_PORT)
    try:
        _append_to_inbox(msg, sender, password)
    except (imaplib.IMAP4.error, OSError) as e:
        raise OSError(f"{smtp_error}; zapis przez IMAP też się nie udał: {e}") from e
    return CHANNEL_IMAP


def _all_in_demo_mailbox(sender: str, recipients: Sequence[str]) -> bool:
    """True when every recipient is the sender's mailbox or one of its plus-addresses, so putting
    the message into that INBOX is a real delivery and not a pretend one."""
    local, _, domain = sender.strip().lower().partition("@")
    if not local or not domain or not recipients:
        return False
    for address in recipients:
        r_local, _, r_domain = address.strip().lower().partition("@")
        if r_domain != domain or r_local.partition("+")[0] != local:
            return False
    return True


def _append_to_inbox(msg: EmailMessage, address: str, password: str) -> None:
    """IMAP APPEND of the exact RFC 822 message into INBOX, unread (as demo/inject_offers.py)."""
    with imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=ssl.create_default_context(),
                           timeout=TIMEOUT_S) as imap:
        imap.login(address, password)
        typ, data = imap.append("INBOX", "", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        if typ != "OK":
            raise OSError(f"serwer IMAP odrzucił wiadomość: {data!r}")


# ---------------------------------------------------------------- receive

@dataclass(frozen=True)
class IncomingEmail:
    message_id: str
    sender: str                 # the From header, decoded ("Firma <a@x>")
    to: str                     # the To header, decoded
    subject: str
    date: datetime | None       # the Date header; None when missing or malformed
    body: str                   # plain text; stripped HTML when there is no text part
    attachments: list[Attachment] = field(default_factory=list)

    @property
    def sender_address(self) -> str:
        """The bare From address, lower-case, for matching to crm.kontrahent.email."""
        return parseaddr(self.sender)[1].lower()


class _TextFromHtml(HTMLParser):
    _BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _strip_html(html: str) -> str:
    p = _TextFromHtml()
    p.feed(html)
    p.close()
    lines = (" ".join(line.split()) for line in "".join(p.parts).splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _decoded(value: str) -> str:
    """Decode RFC 2047 words that some mailers leave inside filenames."""
    if "=?" not in value:
        return value
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, LookupError):
        return value


def _part_text(part: Message) -> str:
    try:
        return str(part.get_content())  # type: ignore[attr-defined]
    except (LookupError, UnicodeError, KeyError):
        payload = part.get_payload(decode=True) or b""
        return payload.decode(part.get_content_charset() or "utf-8", errors="replace") \
            if isinstance(payload, bytes) else str(payload)


def parse_message(raw: bytes) -> IncomingEmail:
    """Pure: raw RFC 822 bytes to an IncomingEmail."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)

    message_id = str(msg.get("Message-ID", "") or "").strip()
    if not message_id:  # stable fallback, so a re-import is still recognised as a duplicate
        message_id = f"<{hashlib.sha256(raw).hexdigest()[:32]}@bez-message-id>"

    when: datetime | None = None
    date_header = msg.get("Date")
    if date_header is not None:
        try:
            when = getattr(date_header, "datetime", None)
        except (TypeError, ValueError):
            when = None

    body = ""
    plain = msg.get_body(preferencelist=("plain",))
    if plain is not None:
        body = _part_text(plain).strip()
    else:
        html = msg.get_body(preferencelist=("html",))
        if html is not None:
            body = _strip_html(_part_text(html))

    attachments: list[Attachment] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        if not filename and part.get_content_disposition() != "attachment":
            continue
        data = part.get_payload(decode=True)
        attachments.append((
            _decoded(filename) if filename else "zalacznik",
            part.get_content_type(),
            data if isinstance(data, bytes) else b"",
        ))

    return IncomingEmail(
        message_id=message_id,
        sender=str(msg.get("From", "") or ""),
        to=str(msg.get("To", "") or ""),
        subject=" ".join(str(msg.get("Subject", "") or "").split()),
        date=when,
        body=body,
        attachments=attachments,
    )


def fetch_unread() -> list[IncomingEmail]:
    """Unread messages in INBOX. Each is marked \\Seen only after it parsed; a bad one stays unread.
    In the simulated mailbox: the demo replies not yet stored (demo_unread)."""
    if mode() == MODE_DEMO:
        return demo_unread()
    address, password = _credentials()
    out: list[IncomingEmail] = []
    with imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=ssl.create_default_context(),
                           timeout=TIMEOUT_S) as imap:
        imap.login(address, password)
        imap.select("INBOX")
        _typ, found = imap.uid("SEARCH", None, "UNSEEN")
        for uid in (found[0] or b"").split():
            _typ, data = imap.uid("FETCH", uid, "(BODY.PEEK[])")  # PEEK: no \Seen yet
            raw = next((part[1] for part in data if isinstance(part, tuple)), None)
            if not isinstance(raw, bytes):
                continue
            try:
                email = parse_message(raw)
            except Exception:  # noqa: BLE001 - one broken message must not stop the rest
                log.exception("Cannot parse IMAP message uid=%s; left unread.", uid.decode())
                continue
            imap.uid("STORE", uid, "+FLAGS", "(\\Seen)")
            out.append(email)
    return out


def demo_unread() -> list[IncomingEmail]:
    """The simulated mailbox: the three contractor offers, built from demo/dokumenty exactly as
    demo/inject_offers.py puts them into Gmail, with Message-IDs fixed per round. They answer an
    inquiry, so they arrive once an inquiry went out through this mailbox (or after Wstrzyknij 3
    oferty). A message already in app.email_przychodzacy counts as read: each round arrives once."""
    from demo.inject_offers import offer_emails   # demo files and fpdf: loaded on first use

    with db.connection() as conn:
        runda = setting(conn, DEMO_ROUND_SETTING, "1")
        asked = conn.execute("SELECT 1 FROM app.wiadomosc WHERE szablon = 'zapytanie_ofertowe' "
                             "AND status = 'przekazana' AND tryb = %s LIMIT 1", (CHANNEL_DEMO,)).fetchone()
        if asked is None and runda == "1":
            return []
        emails = [parse_message(m.as_bytes()) for m in offer_emails(config.demo_inbox(), runda=runda)]
        known = {r["message_id"] for r in conn.execute(
            "SELECT message_id FROM app.email_przychodzacy WHERE message_id = ANY(%s)",
            ([e.message_id for e in emails],)).fetchall()}
    return [e for e in emails if e.message_id not in known]


def demo_new_round(conn: psycopg.Connection[Any]) -> int:
    """Wstrzyknij 3 oferty in the simulated mailbox: the next round, so the offers arrive again."""
    runda = int(setting(conn, DEMO_ROUND_SETTING, "1") or "1") + 1
    conn.execute("INSERT INTO app.ustawienia (klucz, wartosc) VALUES (%s, %s) "
                 "ON CONFLICT (klucz) DO UPDATE SET wartosc = EXCLUDED.wartosc", (DEMO_ROUND_SETTING, str(runda)))
    return runda


# ---------------------------------------------------------------- database (caller opens db.tx)

def store_incoming(conn: psycopg.Connection[Any], email: IncomingEmail, aktor: str) -> int | None:
    """Store one email and its attachments; returns the email_przychodzacy id, None if already stored.

    No app.zdarzenie row: an unassigned email has no project yet (zdarzenie.projekt_id is NOT NULL);
    the audit trigger still records the inserts.
    """
    if conn.execute("SELECT 1 FROM app.email_przychodzacy WHERE message_id = %s",
                    (email.message_id,)).fetchone():
        return None
    now = demo_now(conn)
    plik_ids: list[int] = []
    for filename, mime, data in email.attachments:
        plik_ids.append(conn.execute(
            "INSERT INTO app.plik (projekt_id, krok, nazwa, opis, typ_mime, rozmiar, dane, dodal, dodano) "
            "VALUES (NULL, NULL, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (filename, f"Załącznik e-maila: {email.subject}"[:500], mime, len(data), data, aktor, now),
        ).fetchone()["id"])
    return int(conn.execute(
        "INSERT INTO app.email_przychodzacy (message_id, od, do_adres, temat, tresc, otrzymano, pliki, status) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s::bigint[], 'nowy') RETURNING id",
        (email.message_id, email.sender, email.to, email.subject, email.body, now, plik_ids),
    ).fetchone()["id"])


def record_sent(
    conn: psycopg.Connection[Any],
    *,
    projekt_id: int,
    krok_id: int | None,
    szablon: str,
    do_adres: str | Sequence[str],
    temat: str,
    tresc: str,
    aktor: str,
    kanal: str = CHANNEL_SMTP,
) -> int:
    """Store a sent email in app.wiadomosc (tryb = the delivering channel) and log `email_wyslany`."""
    adres = do_adres if isinstance(do_adres, str) else ", ".join(do_adres)
    now = demo_now(conn)
    wiadomosc_id = int(conn.execute(
        "INSERT INTO app.wiadomosc (projekt_id, krok, szablon, kanal, do_adres, temat, tresc_wyslana, "
        "status, tryb, utworzyl, przekazal, utworzono, przekazano) "
        "VALUES (%s, %s, %s, 'email', %s, %s, %s, 'przekazana', %s, %s, %s, %s, %s) RETURNING id",
        (projekt_id, None if krok_id is None else str(krok_id), szablon, adres, temat, tresc,
         kanal, aktor, aktor, now, now),
    ).fetchone()["id"])
    log_event(conn, projekt_id, "email_wyslany", aktor, krok=krok_id,
              dane={"wiadomosc_id": wiadomosc_id, "do": adres, "temat": temat, "szablon": szablon,
                    "kanal": kanal},
              czas=now)
    return wiadomosc_id


# ---------------------------------------------------------------- Opcje

def status() -> dict[str, Any]:
    """For the Opcje page. Never returns the password."""
    address, password = env("GMAIL_ADDRESS"), env("GMAIL_APP_PASSWORD")
    pattern = env("ALLOWED_EMAIL_PATTERN")
    try:
        re.compile(pattern)
        pattern_valid = bool(pattern)
    except re.error:
        pattern_valid = False
    return {
        "address": address,
        "address_set": bool(address),
        "password_set": bool(password),
        "pattern": pattern,
        "pattern_valid": pattern_valid,
        "ready": bool(address and password and pattern_valid),
        "smtp": f"{SMTP_HOST}:{SMTP_PORT}",
        "imap": f"{IMAP_HOST}:{IMAP_PORT}",
        "kanal": _last_channel,
        "kanal_opis": CHANNEL_LABEL.get(_last_channel or "", CHANNEL_LABEL[""]),
    }


CHANNEL_LABEL = {
    "": f"SMTP (porty {SMTP_PORT}/{SMTP_STARTTLS_PORT}), zapasowo IMAP do skrzynki demo",
    CHANNEL_SMTP: "SMTP (ostatnia wiadomość)",
    CHANNEL_IMAP: "IMAP – SMTP zablokowany, wiadomość dopisana do skrzynki demo",
    CHANNEL_DEMO: "Skrzynka demo: wysyłka zapisana w aplikacji, bez sieci",
}
