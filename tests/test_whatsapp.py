"""WhatsApp: Text und Kontakte dürfen nie beim KI-Modell oder im Log landen."""

from __future__ import annotations

import logging
import urllib.parse
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.interfaces.web import Hub, create_app
from astra.quick import QuickBrain
from astra.tools.builtin import is_blocked_path
from astra.tools.registry import ToolRegistry
from astra.whatsapp import normalize_number

CONTACTS = """\
Anna: 0171 1234567
Max Mustermann: +49 (0)172 7654321
Max Meier: 0043 660 1234567
Mama: +49 30 123456
Kaputt: abc
"""


class FakeBrain:
    def __init__(self):
        self.asked: list[str] = []
        self.notes: list[str] = []

    def ask(self, text, on_text=None, on_status=None, confirm=None):
        self.asked.append(text)
        return "Modell"

    def note_exchange(self, user, reply):
        self.notes.append(user)

    def reset(self):
        pass


@pytest.fixture
def wa(tmp_path):
    inner = FakeBrain()
    brain = QuickBrain(inner, ToolRegistry(), load_config())
    brain._whatsapp.path = tmp_path / "data" / "whatsapp_kontakte.yaml"
    brain._whatsapp.path.parent.mkdir()
    brain._whatsapp.path.write_text(CONTACTS, encoding="utf-8")
    opened: list[str] = []
    brain._whatsapp._open = opened.append
    return brain, inner, opened


def parts(url):
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return query["phone"][0], query["text"][0]


ANNA = "491711234567"
OWN = {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}


@pytest.mark.parametrize("text, number, message", [
    ("Astra schreibe eine WhatsApp an Anna: Dein 3D-Druck ist fertig. Hole ihn bitte von unten ab.",
     ANNA, "Dein 3D-Druck ist fertig. Hole ihn bitte von unten ab."),
    ("Hey Astra, schreibe eine Whats App an Anna. Dein 3D-Druck ist fertig.", ANNA, "Dein 3D-Druck ist fertig."),
    ("schreibe eine whatsapps an anna dein Druck ist fertig", ANNA, "Dein Druck ist fertig"),
    ("Kannst du bitte eine What's App Nachricht an die Anna schicken", None, None),
    ("Schick Anna eine WhatsApp, komm bitte runter & bring 5 € mit", ANNA, "Komm bitte runter & bring 5 € mit"),
    ("Schick bitte Anna mal eine WhatsApp: Hallo", ANNA, "Hallo"),
    ("Schreib an Max Meier per WhatsApp: Hallo", "436601234567", "Hallo"),
    ("WhatsApp an meine Mama: „Bin gleich da“", "4930123456", "Bin gleich da"),
    ("Schreibe eine WhatsApp an Anna Treffen um 18:30 Uhr", ANNA, "Treffen um 18:30 Uhr"),
    ("Schreibe eine WhatsApp an Max Mustermann, wichtig: komm runter", "491727654321", "Wichtig: komm runter"),
    ("Schreibe eine WhatsApp an Anna mit dem Text Hallo", ANNA, "Hallo"),
])
def test_befehle(wa, text, number, message):
    brain, inner, opened = wa
    reply = brain.ask(text)
    assert inner.asked == []
    if number:
        assert [parts(u) for u in opened] == [(number, message)]
        assert "Enter" in reply and "Anna" not in reply and message not in reply


@pytest.mark.parametrize("text", [
    "Kannst du Anna per WhatsApp sagen, dass der Druck fertig ist?",
    "Was steht in meinem WhatsApp Chat mit Anna?",
    "Anna wartet auf WhatsApp",
    "Schreibe eine WhatsApp",
    "Schreibe eine WhatsApp an Unbekannt: geheim",
])
def test_unverstandenes_geht_nie_ans_modell(wa, text):
    brain, inner, opened = wa
    assert brain.ask(text)
    assert inner.asked == [] and opened == []


def test_rueckfragen_bleiben_privat(wa):
    brain, inner, opened = wa
    assert "An wen" in brain.ask("Schreibe eine WhatsApp")
    assert "Was soll" in brain.ask("Anna")
    brain.ask("Dein Druck ist fertig")
    assert parts(opened[0]) == (ANNA, "Dein Druck ist fertig")
    assert inner.asked == []
    assert brain.ask("Wie wird das Wetter?") == "Modell"   # danach wieder normal


def test_falscher_name_behaelt_text(wa):
    brain, inner, opened = wa
    # "Anna Schmidt" gibt es nicht -> nicht einfach an "Anna" schicken
    assert "finde ich nicht" in brain.ask("WhatsApp an Anna Schmidt: Hallo")
    brain.ask("Mama")
    assert parts(opened[0]) == ("4930123456", "Hallo")


def test_mehrdeutiger_vorname(wa):
    brain, _inner, opened = wa
    reply = brain.ask("Schreibe eine WhatsApp an Max: Hallo")
    assert "mehrere" in reply and "Max" not in reply and opened == []
    brain.ask("Max Meier")
    assert parts(opened[0]) == ("436601234567", "Hallo")


def test_abbrechen_reset_und_ablauf(wa):
    brain, inner, opened = wa
    brain.ask("WhatsApp an Anna")
    assert brain.ask("Abbrechen") == "Okay, keine WhatsApp."
    brain.ask("WhatsApp an Anna")
    brain.reset()
    assert brain.ask("Hallo") == "Modell"
    brain.ask("WhatsApp an Anna")
    brain._whatsapp._clock = lambda: float("inf")
    assert brain.ask("Hallo") == "Modell"
    assert opened == []


def test_gilt_auch_ohne_schnellbefehle(wa):
    brain, inner, opened = wa
    brain._config.data["quick_commands"] = False
    brain.ask("WhatsApp an Anna: Hallo")
    assert inner.asked == [] and len(opened) == 1


def test_oeffnen_ungueltig_und_zu_lang(wa):
    brain, _inner, opened = wa
    assert brain.ask("Öffne WhatsApp") == "WhatsApp ist offen."
    assert opened == ["whatsapp://"]
    assert "ungültig" in brain.ask("WhatsApp an Kaputt: Hallo")
    assert "zu lang" in brain.ask("WhatsApp an Anna: " + "ä" * 1000)
    assert len(opened) == 1


def test_vorlage_wird_angelegt(wa):
    brain, *_ = wa
    path = brain._whatsapp.path
    path.unlink()
    assert "noch keine" in brain.ask("WhatsApp an Anna: Hallo")
    assert "Name: Nummer" in path.read_text(encoding="utf-8")
    assert is_blocked_path(Path(path))


def test_nummern():
    assert normalize_number("0171/123-4567") == ANNA
    assert normalize_number("+49 171 1234567") == ANNA
    assert normalize_number("0049 171 1234567") == ANNA
    assert normalize_number("0660 1234567", "43") == "436601234567"
    assert normalize_number("123") == normalize_number("") == normalize_number("0171x1234567") == ""


def test_hud_kein_log_kein_verlauf(wa, caplog):
    brain, inner, opened = wa
    app = create_app(load_config(), lambda: brain, Hub())
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    token = app.state.ws_token
    with caplog.at_level(logging.DEBUG, logger="astra"), \
            client.websocket_connect(f"/ws?token={token}", headers=OWN) as ws:
        for text in ("Schreibe eine WhatsApp an Anna", "Geheimer Inhalt"):
            ws.send_json({"type": "message", "text": text})
            while ws.receive_json()["type"] != "done":
                pass
    assert parts(opened[0]) == (ANNA, "Geheimer Inhalt")
    assert inner.asked == inner.notes == []
    assert "Geheimer" not in caplog.text and "Anna" not in caplog.text and ANNA not in caplog.text
