"""app.mail without network: the allowlist, send() refusing before it connects, parse_message()."""

from __future__ import annotations

from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any

import pytest

from app import mail

PATTERN = r"^remonty\.demo(\+[a-z0-9_-]+)?@gmail\.com$"
PDF = b"%PDF-1.4\n% synthetic test file\n%%EOF\n"


REAL_MODE = mail.mode   # the autouse fixture pins Gmail; the mode tests call the real function


@pytest.fixture(autouse=True)
def demo_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", PATTERN)
    monkeypatch.setenv("GMAIL_ADDRESS", "remonty.demo@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.setattr(mail, "mode", lambda: mail.MODE_GMAIL)   # real Gmail unless a test says otherwise


class FakeSMTP:
    """Stands in for smtplib.SMTP_SSL and records what would have been sent."""

    instances: list[FakeSMTP] = []

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.host, self.port = host, port
        self.logged_in: tuple[str, str] | None = None
        self.sent: list[tuple[EmailMessage, str, list[str]]] = []
        FakeSMTP.instances.append(self)

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def login(self, user: str, password: str) -> None:
        self.logged_in = (user, password)

    def send_message(self, msg: EmailMessage, from_addr: str, to_addrs: list[str]) -> None:
        self.sent.append((msg, from_addr, to_addrs))


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> type[FakeSMTP]:
    FakeSMTP.instances = []
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


# ---------------------------------------------------------------- allowlist

@pytest.mark.parametrize("address", [
    "remonty.demo@gmail.com",
    "remonty.demo+wykonawca1@gmail.com",
    "remonty.demo+w123@gmail.com",
])
def test_allowlist_accepts_the_demo_inbox_and_its_plus_addresses(address: str) -> None:
    assert mail.allowed(address)


@pytest.mark.parametrize("address", [
    "jan.kowalski@gmail.com",
    "remonty.demo@gmail.com.evil.pl",      # fullmatch, not search
    "xremonty.demo@gmail.com",
    "remonty.demo+Wielkie@gmail.com",
    "remonty.demo+a@gmail.com\nBcc: obcy@example.com",
    "",
])
def test_allowlist_refuses_everything_else(address: str) -> None:
    assert not mail.allowed(address)


def test_empty_pattern_allows_nobody(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", "")
    assert not mail.allowed("remonty.demo@gmail.com")


def test_broken_pattern_allows_nobody(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", "([")
    assert not mail.allowed("remonty.demo@gmail.com")


def test_refusal_names_the_address_in_polish() -> None:
    err = mail.RecipientRefused("obcy@example.com")
    assert "obcy@example.com" in str(err)
    assert "nie jest dozwolony" in str(err)


# ---------------------------------------------------------------- send

@pytest.mark.parametrize("kwargs", [
    {"to": ["remonty.demo+w1@gmail.com", "obcy@example.com"]},
    {"to": "remonty.demo+w1@gmail.com, obcy@example.com"},
    {"to": "Pan Obcy <obcy@example.com>"},
    {"to": "remonty.demo+w1@gmail.com", "bcc": ["remonty.demo+w2@gmail.com", "obcy@example.com"]},
])
def test_send_refuses_a_bad_recipient_before_connecting(fake_smtp: type[FakeSMTP], kwargs: dict[str, Any]) -> None:
    with pytest.raises(mail.RecipientRefused) as refused:
        mail.send(subject="Temat", body="Treść", **kwargs)
    assert refused.value.address == "obcy@example.com"
    assert fake_smtp.instances == []


def test_send_refuses_header_injection(fake_smtp: type[FakeSMTP]) -> None:
    with pytest.raises(mail.RecipientRefused):
        mail.send("remonty.demo+w1@gmail.com\r\nBcc: obcy@example.com", "Temat", "Treść")
    assert fake_smtp.instances == []


def test_send_refuses_everyone_when_pattern_is_missing(fake_smtp: type[FakeSMTP],
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ALLOWED_EMAIL_PATTERN")
    with pytest.raises(mail.RecipientRefused):
        mail.send("remonty.demo@gmail.com", "Temat", "Treść")
    assert fake_smtp.instances == []


def test_send_without_credentials_does_not_connect(fake_smtp: type[FakeSMTP],
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "")
    with pytest.raises(mail.MailNotConfigured, match="GMAIL_APP_PASSWORD"):
        mail.send("remonty.demo+w1@gmail.com", "Temat", "Treść")
    assert fake_smtp.instances == []


def test_send_delivers_utf8_with_attachment_and_hidden_bcc(fake_smtp: type[FakeSMTP]) -> None:
    message_id, channel = mail.send(
        "Zarząd <remonty.demo+zarzad@gmail.com>",
        "Zestawienie ofert – balkony, piony 3–5",
        "Dzień dobry,\nw załączniku zestawienie ofert.\nŻółć",
        bcc=["remonty.demo+w7@gmail.com"],
        attachments=[("zestawienie_łódź.pdf", "application/pdf", PDF)],
    )
    [smtp] = fake_smtp.instances
    assert (smtp.host, smtp.port) == ("smtp.gmail.com", 465)
    assert smtp.logged_in == ("remonty.demo@gmail.com", "abcdefghijklmnop")
    [(msg, from_addr, to_addrs)] = smtp.sent
    assert from_addr == "remonty.demo@gmail.com"
    assert to_addrs == ["remonty.demo+zarzad@gmail.com", "remonty.demo+w7@gmail.com"]
    assert msg["Message-ID"] == message_id
    assert channel == "smtp"
    assert msg["Bcc"] is None

    parsed = mail.parse_message(msg.as_bytes())
    assert parsed.message_id == message_id
    assert parsed.subject == "Zestawienie ofert – balkony, piony 3–5"
    assert parseaddr(parsed.to) == ("Zarząd", "remonty.demo+zarzad@gmail.com")
    assert "Żółć" in parsed.body
    assert parsed.attachments == [("zestawienie_łódź.pdf", "application/pdf", PDF)]


# ---------------------------------------------------------------- parse_message

def _offer_email() -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = "Fasadex s.c. <remonty.demo+wykonawca2@gmail.com>"
    msg["To"] = "remonty.demo@gmail.com"
    msg["Subject"] = "Oferta – remont balkonów, Lipowa 14, piony 3–5 (zażółć gęślą jaźń)"
    msg["Date"] = "Mon, 17 May 2027 09:30:00 +0200"
    msg["Message-ID"] = "<oferta-2@example.test>"
    msg.set_content("Dzień dobry,\nprzesyłamy ofertę na remont płyt balkonowych.\nZ poważaniem")
    msg.add_attachment(PDF, maintype="application", subtype="pdf", filename="Oferta_Fasadex_ąę.pdf")
    return msg


def test_parse_message_round_trip_with_pdf_and_polish_subject() -> None:
    parsed = mail.parse_message(_offer_email().as_bytes())
    assert parsed.message_id == "<oferta-2@example.test>"
    assert parseaddr(parsed.sender) == ("Fasadex s.c.", "remonty.demo+wykonawca2@gmail.com")
    assert parsed.sender_address == "remonty.demo+wykonawca2@gmail.com"
    assert parsed.to == "remonty.demo@gmail.com"
    assert parsed.subject == "Oferta – remont balkonów, Lipowa 14, piony 3–5 (zażółć gęślą jaźń)"
    assert parsed.date is not None and (parsed.date.year, parsed.date.month, parsed.date.day) == (2027, 5, 17)
    assert parsed.body.startswith("Dzień dobry,")
    assert parsed.attachments == [("Oferta_Fasadex_ąę.pdf", "application/pdf", PDF)]


def test_parse_message_falls_back_to_stripped_html() -> None:
    msg = EmailMessage()
    msg["From"] = "remonty.demo+w5@gmail.com"
    msg["Subject"] = "Pytanie"
    msg.set_content("<html><head><style>p{color:red}</style></head><body><p>Kiedy <b>remont</b>?</p>"
                    "<p>Pozdrawiam&nbsp;Anna</p></body></html>", subtype="html")
    parsed = mail.parse_message(msg.as_bytes())
    assert parsed.body == "Kiedy remont?\n\nPozdrawiam Anna"
    assert parsed.attachments == []


def test_parse_message_without_message_id_gets_a_stable_one() -> None:
    msg = _offer_email()
    del msg["Message-ID"]
    raw = msg.as_bytes()
    first, second = mail.parse_message(raw), mail.parse_message(raw)
    assert first.message_id == second.message_id
    assert first.message_id.startswith("<") and first.message_id.endswith(">")


def test_parse_message_decodes_rfc2047_filenames() -> None:
    msg = EmailMessage()
    msg["From"] = "remonty.demo+w1@gmail.com"
    msg["Subject"] = "Faktura"
    msg.set_content("W załączniku.")
    msg.add_attachment(b"<Faktura/>", maintype="application", subtype="xml", filename="x.xml")
    raw = msg.as_bytes().replace(b'filename="x.xml"', b'filename="=?utf-8?q?faktura_=C5=BC.xml?="')
    [(name, mime, data)] = mail.parse_message(raw).attachments
    assert (name, mime, data) == ("faktura ż.xml", "application/xml", b"<Faktura/>")


# ---------------------------------------------------------------- status

def test_status_reports_configuration_without_the_password() -> None:
    s = mail.status()
    assert s["address"] == "remonty.demo@gmail.com"
    assert s["address_set"] and s["password_set"] and s["pattern_valid"] and s["ready"]
    assert s["pattern"] == PATTERN
    assert "abcd" not in repr(s)


def test_status_not_ready_without_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "")
    s = mail.status()
    assert not s["password_set"] and not s["ready"]


# ---------------------------------------------------------------- fetch_unread (fake IMAP)

class FakeIMAP:
    """Two unread messages; records which UIDs get \\Seen."""

    instance: FakeIMAP | None = None

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.host, self.port = host, port
        self.messages = {b"1": _offer_email().as_bytes(), b"2": b"BROKEN"}
        self.seen: list[bytes] = []
        FakeIMAP.instance = self

    def __enter__(self) -> FakeIMAP:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        return "OK", [b"logged in"]

    def select(self, mailbox: str) -> tuple[str, list[bytes]]:
        assert mailbox == "INBOX"
        return "OK", [b"2"]

    def uid(self, command: str, *args: Any) -> tuple[str, list[Any]]:
        if command == "SEARCH":
            assert "UNSEEN" in args
            return "OK", [b"1 2"]
        if command == "FETCH":
            assert args[1] == "(BODY.PEEK[])"
            return "OK", [(b"1 (UID " + args[0] + b" BODY[] {9}", self.messages[args[0]]), b")"]
        if command == "STORE":
            self.seen.append(args[0])
            return "OK", []
        raise AssertionError(command)


def test_fetch_unread_marks_seen_only_what_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    real_parse = mail.parse_message

    def parse(raw: bytes) -> mail.IncomingEmail:
        if raw == b"BROKEN":
            raise ValueError("cannot parse")
        return real_parse(raw)

    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(mail, "parse_message", parse)
    emails = mail.fetch_unread()
    assert [e.message_id for e in emails] == ["<oferta-2@example.test>"]
    assert FakeIMAP.instance is not None and FakeIMAP.instance.seen == [b"1"]
    assert (FakeIMAP.instance.host, FakeIMAP.instance.port) == ("imap.gmail.com", 993)


# ---------------------------------------------------------------- DB helpers (fake connection)

class FakeConn:
    """Answers the few queries store_incoming / record_sent make; checks placeholders match params."""

    def __init__(self, existing: bool = False) -> None:
        self.existing = existing
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.next_id = 100

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> FakeConn:
        params = tuple(params or ())
        assert sql.count("%s") == len(params), sql
        self.calls.append((sql, params))
        self._sql = sql
        return self

    def fetchone(self) -> dict[str, Any] | None:
        if "AS teraz" in self._sql:
            from datetime import datetime
            return {"teraz": datetime(2027, 5, 17, 10, 0)}
        if self._sql.startswith("SELECT 1 FROM app.email_przychodzacy"):
            return {"?column?": 1} if self.existing else None
        self.next_id += 1
        return {"id": self.next_id}


def test_store_incoming_saves_attachments_then_the_email() -> None:
    conn = FakeConn()
    email = mail.parse_message(_offer_email().as_bytes())
    new_id = mail.store_incoming(conn, email, "bolek")  # type: ignore[arg-type]
    inserts = [(sql, p) for sql, p in conn.calls if sql.startswith("INSERT")]
    assert [sql.split()[2] for sql, _ in inserts] == ["app.plik", "app.email_przychodzacy"]
    plik_params, email_params = inserts[0][1], inserts[1][1]
    assert plik_params[0] == "Oferta_Fasadex_ąę.pdf" and plik_params[4] == PDF and plik_params[5] == "bolek"
    assert email_params[0] == "<oferta-2@example.test>" and email_params[6] == [101]
    assert new_id == 102


def test_store_incoming_skips_a_known_message_id() -> None:
    conn = FakeConn(existing=True)
    email = mail.parse_message(_offer_email().as_bytes())
    assert mail.store_incoming(conn, email, "bolek") is None  # type: ignore[arg-type]
    assert not any(sql.startswith("INSERT") for sql, _ in conn.calls)


def test_record_sent_stores_the_message_and_logs_the_event() -> None:
    conn = FakeConn()
    wid = mail.record_sent(conn, projekt_id=1, krok_id=7, szablon="zapytanie_ofertowe",  # type: ignore[arg-type]
                           do_adres=["remonty.demo+wykonawca1@gmail.com", "remonty.demo+wykonawca2@gmail.com"],
                           temat="Zapytanie ofertowe", tresc="Treść", aktor="bolek")
    inserts = [(sql, p) for sql, p in conn.calls if sql.startswith("INSERT")]
    assert [sql.split()[2] for sql, _ in inserts] == ["app.wiadomosc", "app.zdarzenie"]
    w = inserts[0][1]
    assert w[:3] == (1, "7", "zapytanie_ofertowe")
    assert w[3] == "remonty.demo+wykonawca1@gmail.com, remonty.demo+wykonawca2@gmail.com"
    event = inserts[1][1]
    assert event[:4] == (1, "email_wyslany", "7", "bolek")
    assert event[4].obj["wiadomosc_id"] == wid


def test_send_falls_back_to_starttls_587_when_465_is_unreachable(monkeypatch) -> None:
    """Some hosts (e.g. Render's free tier) block port 465; the message then goes out on 587."""
    import smtplib
    from app import mail as m
    monkeypatch.setenv("GMAIL_ADDRESS", "vava.demo.case@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcdabcdabcdabcd")
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", r"^vava\.demo\.case(\+[a-z0-9_-]+)?@gmail\.com$")
    sent: dict = {}

    def unreachable(*a, **k):
        raise OSError(101, "Network is unreachable")

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["port"] = port
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def starttls(self, context=None): sent["tls"] = True
        def login(self, user, password): sent["login"] = user
        def send_message(self, msg, from_addr=None, to_addrs=None): sent["to"] = to_addrs

    monkeypatch.setattr(smtplib, "SMTP_SSL", unreachable)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    m.send(["vava.demo.case+wykonawca1@gmail.com"], "Temat", "Treść")
    assert sent == {"port": 587, "tls": True, "login": "vava.demo.case@gmail.com", "to": ["vava.demo.case+wykonawca1@gmail.com"]}


# ---------------------------------------------------------------- IMAP fallback (SMTP blocked)

class FakeAppendIMAP:
    """Stands in for imaplib.IMAP4_SSL and records APPENDs."""

    instances: list[FakeAppendIMAP] = []
    answer = "OK"

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.host, self.port = host, port
        self.logged_in: tuple[str, str] | None = None
        self.appended: list[tuple[str, bytes]] = []
        FakeAppendIMAP.instances.append(self)

    def __enter__(self) -> FakeAppendIMAP:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        self.logged_in = (user, password)
        return "OK", [b"logged in"]

    def append(self, mailbox: str, flags: str, date_time: str, message: bytes) -> tuple[str, list[bytes]]:
        self.appended.append((mailbox, message))
        return self.answer, [b"APPEND done"]


@pytest.fixture
def smtp_blocked(monkeypatch: pytest.MonkeyPatch) -> type[FakeAppendIMAP]:
    """Both SMTP ports unreachable, as on Render's free tier; IMAP works."""
    def unreachable(*args: Any, **kwargs: Any) -> None:
        raise OSError(101, "Network is unreachable")

    FakeAppendIMAP.instances, FakeAppendIMAP.answer = [], "OK"
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", unreachable)
    monkeypatch.setattr(mail.smtplib, "SMTP", unreachable)
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", FakeAppendIMAP)
    return FakeAppendIMAP


def test_send_falls_back_to_imap_append_when_both_smtp_ports_are_unreachable(
        smtp_blocked: type[FakeAppendIMAP]) -> None:
    sent = mail.send('"Zarząd WM Lipowa 14" <remonty.demo+zarzad-lipowa14@gmail.com>', "Uchwała – balkony",
                     "Dzień dobry,\nŻółć", bcc=["remonty.demo+wykonawca-budmax@gmail.com"],
                     attachments=[("uchwała.pdf", "application/pdf", PDF)])
    assert sent.channel == "imap"
    [imap] = smtp_blocked.instances
    assert (imap.host, imap.port) == ("imap.gmail.com", 993)
    assert imap.logged_in == ("remonty.demo@gmail.com", "abcdefghijklmnop")
    [(mailbox, raw)] = imap.appended
    assert mailbox == "INBOX"
    parsed = mail.parse_message(raw)
    assert parsed.message_id == sent.message_id
    assert parseaddr(parsed.to) == ("Zarząd WM Lipowa 14", "remonty.demo+zarzad-lipowa14@gmail.com")
    assert "wykonawca-budmax" not in raw.decode("ascii", "replace")     # Bcc stays hidden
    assert parsed.attachments == [("uchwała.pdf", "application/pdf", PDF)]
    assert mail.status()["kanal"] == "imap"


def test_imap_copy_is_from_the_demo_account_so_the_inbox_check_skips_it(
        smtp_blocked: type[FakeAppendIMAP]) -> None:
    """Sprawdź skrzynkę skips mail whose sender is GMAIL_ADDRESS; the appended copy must be such mail."""
    mail.send("remonty.demo+wykonawca-budmax@gmail.com", "Zapytanie ofertowe", "Treść")
    [(_, raw)] = smtp_blocked.instances[0].appended
    own = mail.status()["address"].strip().lower()
    assert mail.parse_message(raw).sender_address == own


def test_imap_fallback_still_checks_the_allowlist_first(smtp_blocked: type[FakeAppendIMAP]) -> None:
    with pytest.raises(mail.RecipientRefused):
        mail.send(["remonty.demo+zarzad@gmail.com", "obcy@example.com"], "Temat", "Treść")
    assert smtp_blocked.instances == []


def test_imap_fallback_only_for_the_demo_mailbox(smtp_blocked: type[FakeAppendIMAP],
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """If the pattern ever allowed another mailbox, an INBOX copy would not be a delivery: no fallback."""
    monkeypatch.setenv("ALLOWED_EMAIL_PATTERN", r"^(remonty\.demo|inny\.adres)(\+[a-z0-9_-]+)?@gmail\.com$")
    with pytest.raises(OSError, match="serwer SMTP niedostępny"):
        mail.send(["remonty.demo+zarzad@gmail.com", "inny.adres@gmail.com"], "Temat", "Treść")
    assert smtp_blocked.instances == []


def test_imap_fallback_failure_reports_both_errors(smtp_blocked: type[FakeAppendIMAP]) -> None:
    smtp_blocked.answer = "NO"
    with pytest.raises(OSError, match="port 587.*IMAP też się nie udał"):
        mail.send("remonty.demo+zarzad@gmail.com", "Temat", "Treść")


def test_smtp_auth_error_is_not_masked_by_the_imap_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    import smtplib

    class BadLogin(FakeSMTP):
        def login(self, user: str, password: str) -> None:
            raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")

    FakeAppendIMAP.instances = []
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", BadLogin)
    monkeypatch.setattr(mail.imaplib, "IMAP4_SSL", FakeAppendIMAP)
    with pytest.raises(smtplib.SMTPAuthenticationError):
        mail.send("remonty.demo+zarzad@gmail.com", "Temat", "Treść")
    assert FakeAppendIMAP.instances == []


def test_record_sent_stores_the_channel() -> None:
    conn = FakeConn()
    mail.record_sent(conn, projekt_id=1, krok_id=None, szablon="x", do_adres="remonty.demo+a@gmail.com",  # type: ignore[arg-type]
                     temat="T", tresc="B", aktor="bolek", kanal="imap")
    w_sql, w = next((sql, p) for sql, p in conn.calls if sql.startswith("INSERT INTO app.wiadomosc"))
    assert "imap" in w
    event = next(p for sql, p in conn.calls if sql.startswith("INSERT INTO app.zdarzenie"))
    assert event[4].obj["kanal"] == "imap"


# ---------------------------------------------------------------- recipient names (drafts helpers)

def test_header_address_puts_name_and_role_in_the_to_header(fake_smtp: type[FakeSMTP]) -> None:
    from app import drafts

    values = {"imie_nazwisko": "Jan Nowak", drafts.ROLE: "prezes zarządu, WM Lipowa 14"}
    header = drafts.header_address("remonty.demo+zarzad-lipowa14-prezes@gmail.com", values)
    assert header == '"Jan Nowak (prezes zarządu, WM Lipowa 14)" <remonty.demo+zarzad-lipowa14-prezes@gmail.com>'
    mail.send(header, "Temat", "Treść")
    [(msg, _, to_addrs)] = fake_smtp.instances[0].sent
    assert to_addrs == ["remonty.demo+zarzad-lipowa14-prezes@gmail.com"]
    assert parseaddr(mail.parse_message(msg.as_bytes()).to) == (
        "Jan Nowak (prezes zarządu, WM Lipowa 14)", "remonty.demo+zarzad-lipowa14-prezes@gmail.com")


def test_header_address_without_a_name_is_the_bare_address() -> None:
    from app import drafts

    assert drafts.header_address("remonty.demo+a@gmail.com", {}) == "remonty.demo+a@gmail.com"
    assert drafts.header_address("remonty.demo+a@gmail.com", {"imie_nazwisko": "Szanowni Państwo"}) \
        == "remonty.demo+a@gmail.com"
    assert drafts.header_address("remonty.demo+a@gmail.com", {"firma": 'Firma "X"'}) \
        == "\"Firma 'X'\" <remonty.demo+a@gmail.com>"


def test_recipients_render_as_name_role_and_small_address() -> None:
    from app.web import templates

    macro = templates.env.get_template("bloki/_adresaci.html").module.lista  # type: ignore[attr-defined]
    out = str(macro([{"nazwa": "Fasadex s.c.", "rola": "wykonawca", "adres": "remonty.demo+wykonawca2@gmail.com"},
                     "12 właścicieli w kopii ukrytej (BCC)"]))
    assert "Fasadex s.c. (wykonawca) <small>remonty.demo+wykonawca2@gmail.com</small>" in out
    assert out.endswith("12 właścicieli w kopii ukrytej (BCC)")


# ---------------------------------------------------------------- the simulated mailbox (mode "demo")

def _no_network(*_args: Any, **_kwargs: Any) -> None:
    raise AssertionError("the simulated mailbox must not open a connection")


@pytest.fixture
def demo_mailbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mail, "mode", lambda: mail.MODE_DEMO)
    for module, name in ((mail.smtplib, "SMTP_SSL"), (mail.smtplib, "SMTP"), (mail.imaplib, "IMAP4_SSL")):
        monkeypatch.setattr(module, name, _no_network)


class _Rows:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def fetchone(self) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return self.rows


class InboxConn:
    """Answers the settings and the known Message-IDs, as app.ustawienia and app.email_przychodzacy would."""

    def __init__(self, settings: dict[str, str] | None = None, known: set[str] | None = None,
                 asked: bool = True) -> None:
        self.settings = settings or {}
        self.known = known or set()
        self.asked = asked          # an inquiry went out through the simulated mailbox

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> _Rows:
        params = tuple(params or ())
        assert sql.count("%s") == len(params), sql
        if "app.ustawienia" in sql and sql.lstrip().startswith("SELECT"):
            value = self.settings.get(params[0])
            return _Rows([] if value is None else [{"wartosc": value}])
        if "app.ustawienia" in sql:
            self.settings[params[0]] = params[1]
            return _Rows([])
        if "app.wiadomosc" in sql:
            return _Rows([{"?column?": 1}] if self.asked else [])
        return _Rows([{"message_id": m} for m in params[0] if m in self.known])


def _with_conn(monkeypatch: pytest.MonkeyPatch, conn: InboxConn) -> None:
    import contextlib

    monkeypatch.setattr(mail.db, "connection", lambda: contextlib.nullcontext(conn))


def test_mode_reads_the_setting_and_defaults_to_gmail(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_conn(monkeypatch, InboxConn({mail.MODE_SETTING: "demo"}))
    assert REAL_MODE() == mail.MODE_DEMO
    _with_conn(monkeypatch, InboxConn({mail.MODE_SETTING: "cokolwiek"}))
    assert REAL_MODE() == mail.MODE_GMAIL
    _with_conn(monkeypatch, InboxConn())
    assert REAL_MODE() == mail.MODE_GMAIL

    def unavailable() -> None:
        raise mail.db.DatabaseUnavailable("brak bazy")

    monkeypatch.setattr(mail.db, "connection", unavailable)
    assert REAL_MODE() == mail.MODE_GMAIL


def test_demo_mode_records_the_send_without_a_connection_or_a_password(
        demo_mailbox: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GMAIL_APP_PASSWORD")
    sent = mail.send('"Jan Nowak (prezes)" <remonty.demo+zarzad@gmail.com>', "Temat", "Treść",
                     bcc=["remonty.demo+lokal-1@gmail.com"], attachments=[("a.pdf", "application/pdf", PDF)])
    assert sent.channel == mail.CHANNEL_DEMO and sent.message_id.startswith("<")
    assert mail.status()["kanal"] == mail.CHANNEL_DEMO


@pytest.mark.parametrize("kwargs", [
    {"to": ["remonty.demo+zarzad@gmail.com", "obcy@example.com"]},
    {"to": "remonty.demo+zarzad@gmail.com", "bcc": ["obcy@example.com"]},
    {"to": "remonty.demo+w1@gmail.com\r\nBcc: obcy@example.com"},
])
def test_demo_mode_keeps_the_allowlist(demo_mailbox: None, kwargs: dict[str, Any]) -> None:
    with pytest.raises(mail.RecipientRefused):
        mail.send(subject="Temat", body="Treść", **kwargs)


def test_demo_inbox_delivers_the_three_offers_once_per_round(demo_mailbox: None,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    conn = InboxConn()
    _with_conn(monkeypatch, conn)
    first = mail.fetch_unread()
    assert [e.sender_address for e in first] == [f"remonty.demo+wykonawca{i}@gmail.com" for i in (1, 2, 3)]
    assert [e.message_id for e in first] == [f"<oferta{i}.runda1@skrzynka-demo>" for i in (1, 2, 3)]
    for e, i in zip(first, (1, 2, 3), strict=True):
        [(name, mime, data)] = e.attachments
        assert name == f"oferta_wykonawca{i}_lipowa14.pdf" and mime == "application/pdf" and data[:4] == b"%PDF"
        assert "Lipowej 14" in e.body and "tel. +48" in e.body and e.to == "remonty.demo@gmail.com"

    conn.known = {e.message_id for e in first}      # stored by Sprawdź skrzynkę: read
    assert mail.fetch_unread() == []

    assert mail.demo_new_round(conn) == 2             # Wstrzyknij 3 oferty
    again = mail.fetch_unread()
    assert [e.message_id for e in again] == [f"<oferta{i}.runda2@skrzynka-demo>" for i in (1, 2, 3)]
    assert [e.body for e in again] == [e.body for e in first]


def test_demo_offers_wait_for_the_inquiry_or_wstrzyknij(demo_mailbox: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Start's Sprawdź skrzynkę before the inquiry finds nothing; after Wstrzyknij 3 oferty the offers come anyway."""
    conn = InboxConn(asked=False)
    _with_conn(monkeypatch, conn)
    assert mail.fetch_unread() == []
    mail.demo_new_round(conn)
    assert len(mail.fetch_unread()) == 3
    conn.settings[mail.DEMO_ROUND_SETTING], conn.asked = "1", True
    assert len(mail.fetch_unread()) == 3


def test_demo_offers_match_the_gmail_injector(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same sender, subject, text and PDF as demo/inject_offers.py would append, so the stored AI
    triage answer still applies."""
    from demo import inject_offers
    from demo.make_documents import OUT_DIR, documents_data

    simulated = inject_offers.offer_emails("remonty.demo@gmail.com", runda="1")
    contacts = inject_offers._contacts()
    offers = [d for d in documents_data()["documents"] if d["kind"] == "oferta_wykonawca"]
    for msg, entry in zip(simulated, offers, strict=True):
        contact, phone = contacts[entry["kontrahent_id"]]
        real = inject_offers.build_offer_email(entry, (OUT_DIR / entry["file"]).read_bytes(),
                                               "remonty.demo@gmail.com", contact, phone)
        a, b = mail.parse_message(msg.as_bytes()), mail.parse_message(real.as_bytes())
        assert (a.sender, a.to, a.subject, a.body, a.attachments) == (b.sender, b.to, b.subject, b.body, b.attachments)
