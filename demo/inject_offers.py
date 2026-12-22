"""Put the three contractor offers into the demo inbox (APP_SPEC 9), so the demo never waits for mail.

    python -m demo.inject_offers

IMAP APPEND into INBOX of the demo Gmail account: one unread email per contractor offer, "from" the
contractor's plus-address in the CRM, with the offer PDF attached. Each run gets fresh Message-IDs,
so "Sprawdź skrzynkę" imports them again after a demo reset. Nothing is sent over SMTP.

offer_emails() builds the same three messages for the simulated mailbox (app/mail.py, mode "demo").
"""

from __future__ import annotations

import imaplib
import ssl
import sys
import time
from email import policy
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any

from app.config import env, plus_address
from app.mail import IMAP_HOST, IMAP_PORT, TIMEOUT_S
from db.crm_data import build_crm
from demo.make_documents import OUT_DIR, documents_data, make_documents

BODY = """Dzień dobry,

w odpowiedzi na zapytanie ofertowe przesyłamy ofertę nr {number} na remont płyt balkonowych
w budynku przy ul. Lipowej 14 w Warszawie (piony 3–5). Szczegóły i ceny jednostkowe w załączniku.
Oferta jest ważna {validity} dni.

Z poważaniem
{contact}
{company}
tel. {phone}

--
Dane syntetyczne (demo)
"""


def build_offer_email(entry: dict[str, Any], pdf: bytes, to: str,
                      contact: str = "", phone: str = "", message_id: str | None = None) -> EmailMessage:
    """One offer email as received from the contractor. Pure, so tests can parse it without IMAP.
    Without `message_id` the Message-ID is fresh."""
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = formataddr((entry["company"], entry["sender_email"]))
    msg["To"] = to
    msg["Subject"] = entry["subject"]
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = message_id or make_msgid(idstring=f"oferta{entry['kontrahent_id']}",
                                                 domain=entry["sender_email"].rpartition("@")[2] or None)
    msg.set_content(BODY.format(number=entry["number"], validity=entry["validity_days"], contact=contact,
                                company=entry["company"], phone=phone), charset="utf-8")
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=entry["file"])
    return msg


def _contacts() -> dict[int, tuple[str, str]]:
    """kontrahent id -> (contact person, phone) from the CRM."""
    return {k[0]: (k[8], k[10]) for k in build_crm(plus_address)["kontrahent"]}


def offer_emails(to: str, *, runda: str) -> list[EmailMessage]:
    """The three offer emails for the simulated mailbox: the PDFs as they are in demo/dokumenty (made
    once if missing), the senders from the CRM, and Message-IDs fixed for the round."""
    offers = [d for d in documents_data()["documents"] if d["kind"] == "oferta_wykonawca"]
    if not all((OUT_DIR / d["file"]).is_file() for d in offers):
        make_documents()
    contacts = _contacts()
    out = []
    for entry in offers:
        contact, phone = contacts.get(entry["kontrahent_id"], ("", ""))
        out.append(build_offer_email(entry, (OUT_DIR / entry["file"]).read_bytes(), to, contact, phone,
                                     message_id=f"<oferta{entry['kontrahent_id']}.runda{runda}@skrzynka-demo>"))
    return out


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    address, password = env("GMAIL_ADDRESS"), env("GMAIL_APP_PASSWORD").replace(" ", "")
    if not address or not password:
        print("Błąd: brak GMAIL_ADDRESS lub GMAIL_APP_PASSWORD. Uzupełnij plik .env "
              "(konto demo Gmail z hasłem aplikacji) i uruchom ponownie.", file=sys.stderr)
        return 1

    manifest = make_documents()   # deterministic; also refreshes the senders for this GMAIL_ADDRESS
    offers = [f for f in manifest["files"] if f["kind"] == "oferta_wykonawca"]
    contacts = _contacts()
    try:
        with imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=ssl.create_default_context(),
                               timeout=TIMEOUT_S) as imap:
            imap.login(address, password)
            for entry in offers:
                contact, phone = contacts.get(entry["kontrahent_id"], ("", ""))
                msg = build_offer_email(entry, (OUT_DIR / entry["file"]).read_bytes(), address, contact, phone)
                typ, data = imap.append("INBOX", "", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
                if typ != "OK":
                    print(f"Błąd: serwer odrzucił wiadomość od {entry['company']}: {data!r}", file=sys.stderr)
                    return 1
                print(f"Dodano do skrzynki: {entry['subject']} (od {entry['sender_email']})")
    except imaplib.IMAP4.error as e:
        print(f"Błąd IMAP: {e}. Sprawdź GMAIL_ADDRESS, hasło aplikacji i czy IMAP jest włączony w Gmailu.",
              file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Błąd połączenia z {IMAP_HOST}: {e}", file=sys.stderr)
        return 1
    print(f"Gotowe: {len(offers)} nieprzeczytane oferty w INBOX. W aplikacji kliknij „Sprawdź skrzynkę”.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
