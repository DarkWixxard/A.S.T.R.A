"""Übersetzer und Dolmetscher (astra/translate.py)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.interfaces import cli
from astra.interfaces.web import Hub, create_app
from astra.quick import QuickBrain
from astra.tools.registry import ToolRegistry
from astra.translate import LANGUAGES, Translator, find_language, match
from astra.voice.tts import Speaker, voice_matches


@pytest.mark.parametrize("text, language, phrase", [
    ("Übersetze Wo ist der Bahnhof ins Spanische", "Spanisch", "Wo ist der Bahnhof"),
    ("Hey Astra, übersetze: „Wo ist der Bahnhof?“ ins Spanische.", "Spanisch", "Wo ist der Bahnhof?"),
    ("Übersetze Wo ist der Bahnhof? Ins Spanische.", "Spanisch", "Wo ist der Bahnhof?"),
    ("übersetz mir bitte ich habe Hunger auf Französisch", "Französisch", "ich habe Hunger"),
    ("Übersetze ins Englische: Wie spät ist es?", "Englisch", "Wie spät ist es?"),
    ("Übersetze auf Japanisch guten Morgen", "Japanisch", "guten Morgen"),
    ("Kannst du ich komme später ins Polnische übersetzen?", "Polnisch", "ich komme später"),
    ("Was heißt danke auf Italienisch?", "Italienisch", "danke"),
    ("Wie sagt man auf Türkisch guten Appetit?", "Türkisch", "guten Appetit"),
    ("Wie sage ich, dass ich müde bin, auf Spanisch?", "Spanisch", "dass ich müde bin"),
    ("Was heißt gracias auf Deutsch?", "Deutsch", "gracias"),
    ("Übersetze die Rechnung bitte ins Portugiesische", "Portugiesisch", "die Rechnung bitte"),
])
def test_einzelner_satz(text, language, phrase):
    cmd = match(text)
    assert cmd and cmd.kind == "once"
    assert (cmd.language.name, cmd.text.strip(",")) == (language, phrase)


@pytest.mark.parametrize("text, language", [
    ("Dolmetsche ab jetzt auf Spanisch", "Spanisch"),
    ("Hey Astra, dolmetsche ins Englische.", "Englisch"),
    ("Dolmetsche alles, was ich sage, auf Polnisch", "Polnisch"),
    ("Dolmetsche auf Spanisch ab jetzt bitte", "Spanisch"),
    ("Übersetze ab jetzt alles ins Französische", "Französisch"),
    ("Dolmetscher auf Italienisch", "Italienisch"),
    ("Dolmetscher-Modus an, Spanisch", "Spanisch"),
    ("Starte den Dolmetscher auf Türkisch", "Türkisch"),
    ("aktiere die Dolmetschung nach Spanisch.", "Spanisch"),       # Verhörer aus dem Log
    ("Aktiviere die Dolmetschung ins Englische", "Englisch"),
    ("Aktiviere die Übersetzung nach Spanisch", "Spanisch"),
])
def test_dolmetscher_start(text, language):
    cmd = match(text)
    assert cmd and (cmd.kind, cmd.language.name) == ("start", language)


@pytest.mark.parametrize("text", [
    "Dolmetscher aus", "Hey Astra, Dolmetscher aus.", "Beende den Dolmetscher", "Schalte den Dolmetscher aus",
    "Hör auf zu übersetzen", "Hör bitte auf zu dolmetschen", "Dolmetsche nicht mehr", "Übersetzer stopp",
    "Beende die Übersetzung", "Dolmetschung aus",
])
def test_dolmetscher_stop(text):
    assert match(text).kind == "stop"


@pytest.mark.parametrize("text", [
    "Übersetze das ins Englische",                       # braucht den Gesprächsverlauf
    "Was heißt das auf Deutsch?",
    "Übersetze meine letzte Mail ins Englische",         # braucht Werkzeuge
    "Übersetze die Datei brief.txt ins Spanische",
    "Übersetze den Text auf dem Bildschirm ins Deutsche",
    "Die Übersetzung auf Spanisch", "Mach die Übersetzung auf Spanisch kürzer",
    "Übersetze ins Spanische",                           # kein Text
    "Übersetze Hallo ins Klingonische",                  # unbekannte Sprache
    "Was heißt eigentlich Photosynthese?",
    "Wie ist das Wetter auf Mallorca?",
    "Such mir einen Dolmetscher in Berlin",
    "Stopp",                                             # nur bei laufendem Dolmetscher
    "Übersetze Hallo ins Englische\n[Angehängt: upload:x (a.png)]",
    "",
])
def test_anderes_geht_ans_modell(text):
    assert match(text) is None


def test_ohne_sprache_wird_nachgefragt():
    assert match("Starte den Dolmetscher").kind == "ask"


def test_sprachen_eindeutig():
    assert len({lang.code for lang in LANGUAGES}) == len(LANGUAGES)
    for lang in LANGUAGES:
        assert lang.edge_voice.startswith(lang.code + "-")
        assert find_language(lang.name) is lang
        assert find_language(lang.name + "e") is lang


class FakeLLM:
    def __init__(self, answer="„¿Dónde está la estación?“"):
        self.answer, self.prompts, self.systems = answer, [], []

    def complete(self, prompt, system=""):
        self.prompts.append(prompt)
        self.systems.append(system)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def make(llm=None, **settings):
    cfg = load_config()
    cfg.data["uebersetzer"] = {"modell": "", "aus_nach_minuten": 10, **settings}
    now = [1000.0]
    return Translator(cfg, llm or FakeLLM(), clock=lambda: now[0]), now


def test_uebersetzung_ist_sauber():
    tr, _ = make()
    out = tr.handle("Übersetze Wo ist der Bahnhof ins Spanische")
    assert (out.kind, out.text, out.original) == ("translation", "¿Dónde está la estación?", "Wo ist der Bahnhof")
    assert out.payload()["lang"] == "es-ES" and out.payload()["active"] is False
    assert "Spanisch" in tr._llm.systems[0]
    assert "Wo ist der Bahnhof" in tr._llm.prompts[0]


def test_dolmetscher_uebersetzt_jeden_satz_bis_aus():
    tr, _ = make()
    assert not tr.wants("Was steht heute an?")
    assert tr.handle("Dolmetsche ab jetzt auf Spanisch").active
    out = tr.handle("Was steht heute an?")
    assert out.kind == "translation" and out.original == "Was steht heute an?" and out.active
    # andere Sprache nur für einen Satz, danach weiter Spanisch
    assert tr.handle("Was heißt danke auf Italienisch?").language.name == "Italienisch"
    assert tr.handle("Guten Tag").language.name == "Spanisch"
    assert tr.handle("Dolmetscher aus").active is False
    assert tr.handle("Guten Tag") is None


def test_stopp_beendet_nur_den_laufenden_dolmetscher():
    tr, _ = make()
    assert tr.handle("Stopp") is None
    tr.handle("Dolmetsche auf Spanisch")
    assert tr.handle("Stopp").kind == "mode" and not tr.active


def test_dolmetscher_geht_nach_pause_aus():
    tr, now = make(aus_nach_minuten=5)
    tr.handle("Dolmetsche auf Spanisch")
    now[0] += 299
    assert tr.handle("Hallo").kind == "translation"   # zählt die Pause neu
    now[0] += 299
    assert tr.active
    now[0] += 2
    assert not tr.active and tr.handle("Hallo") is None


def test_leere_antwort_ist_kein_absturz():
    tr, _ = make(FakeLLM(""))
    assert tr.handle("Was heißt danke auf Italienisch?").kind == "hint"


def test_abbruch_verwirft_die_uebersetzung():
    tr, _ = make()
    complete = tr._llm.complete
    tr._llm.complete = lambda *a: (tr.cancel(), complete(*a))[1]
    assert tr.handle("Was heißt danke auf Italienisch?").kind == "cancelled"


# ------------------------------------------------------------------ Einbindung
class FakeBrain:
    def __init__(self):
        self.asked, self.noted = [], []

    def ask(self, text, on_text=None, on_status=None, confirm=None):
        self.asked.append(text)
        return "Modell"

    def note_exchange(self, user, reply):
        self.noted.append((user, reply))

    def reset(self):
        pass


def quick(llm=None, cfg=None):
    inner = FakeBrain()
    brain = QuickBrain(inner, ToolRegistry(), cfg or load_config())
    brain.translator._llm = llm or FakeLLM()
    return brain, inner


def test_quickbrain_uebersetzt_und_merkt_sich_einzelne_saetze():
    brain, inner = quick()
    texts = []
    assert brain.ask("Was heißt Bahnhof auf Spanisch?", texts.append) == "¿Dónde está la estación?"
    assert texts == ["¿Dónde está la estación?"] and inner.asked == []
    assert len(inner.noted) == 1
    brain.ask("Dolmetsche auf Spanisch")
    brain.ask("Guten Tag")
    assert len(inner.noted) == 1            # Dolmetscher-Sätze füllen den Verlauf nicht
    brain.reset()
    assert brain.ask("Guten Tag") == "Modell"


def test_whatsapp_geht_auch_beim_dolmetschen_nicht_ans_modell():
    llm = FakeLLM()
    brain, inner = quick(llm)
    brain.ask("Dolmetsche auf Spanisch")
    assert brain.translate("Schreib eine WhatsApp an Anna: Geheim") is None
    assert not brain.wants_translation("Schreib eine WhatsApp an Anna: Geheim")
    assert llm.prompts == [] and inner.asked == []


def _read_until_done(ws):
    events = []
    while not events or events[-1]["type"] not in ("done", "error"):
        events.append(ws.receive_json())
    return [e for e in events if e["type"] != "status"]


@pytest.fixture
def hud(tmp_path):
    cfg = load_config()
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["logging"]["path"] = str(tmp_path / "logs")
    brain, inner = quick(cfg=cfg)
    app = create_app(cfg, lambda: brain, Hub())
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    with client.websocket_connect(f"/ws?token={app.state.ws_token}", headers={"host": "127.0.0.1:8765"}) as ws:
        def say(text):
            ws.send_json({"type": "message", "text": text})
            return _read_until_done(ws)
        yield say, brain, inner


def test_hud_ereignisse(hud):
    say, _brain, inner = hud
    first, done = say("Übersetze Wo ist der Bahnhof ins Spanische")
    assert first["type"] == "translation" and first["original"] == "Wo ist der Bahnhof"
    assert first["lang"] == "es-ES" and done["type"] == "done"
    assert say("Dolmetsche auf Spanisch")[0] | {"text": ""} == {
        "type": "translate_mode", "text": "", "original": "", "active": True, "seconds": 600,
        "language": "Spanisch", "lang": "es-ES"}
    assert say("Gib mir ein Briefing")[0]["type"] == "translation"
    assert say("Dolmetscher aus")[0]["active"] is False
    say("Wie geht es dir?")
    assert inner.asked == ["Wie geht es dir?"]


def test_hud_fehler_vom_modell(hud):
    say, brain, _inner = hud
    brain.translator._llm = FakeLLM(RuntimeError("Netz weg"))
    assert say("Was heißt danke auf Spanisch?")[-1]["type"] == "error"


def test_sprachmodus(monkeypatch):
    brain, inner = quick()
    heard = iter(["hey astra dolmetsche auf spanisch", "Guten Tag", "Dolmetscher aus"])
    spoken = []

    class FakeListener:
        def __init__(self, _config): pass
        def calibrate(self): pass

        def listen(self, timeout=None, phrase_limit=20):
            try:
                return next(heard)
            except StopIteration:
                raise KeyboardInterrupt from None

    class FakeSpeaker:
        def say(self, text, lang=None):
            spoken.append((text, lang))
            return lang is None                # keine spanische Stimme installiert

    monkeypatch.setattr("astra.voice.stt.Listener", FakeListener)
    cfg = load_config()
    cfg.data["voice"]["follow_up_seconds"] = -1   # ohne Dolmetscher wäre das Aktivierungswort nötig
    cli.run_voice_chat(brain, cfg, FakeSpeaker())
    assert ("¿Dónde está la estación?", "es-ES") in spoken
    assert any("fehlt mir eine Stimme" in text for text, _ in spoken)
    assert ("Dolmetscher aus.", None) in spoken
    assert inner.asked == []


# ------------------------------------------------------------------ Stimmen
def test_speaker_nimmt_stimme_der_zielsprache(monkeypatch):
    cfg = load_config()
    cfg.data["voice"].update(tts_engine="edge")
    sp = Speaker(cfg)
    calls = []
    monkeypatch.setattr(sp, "_say_edge", lambda text, lang=None: calls.append(lang))
    assert sp.say("Hola", lang="es-ES") and sp.say("Hallo") and sp.say("Danke", lang="de-DE")
    assert calls == ["es-ES", None, None]


def test_speaker_offline_stimme_und_zurueck():
    cfg = load_config()
    cfg.data["voice"].update(tts_engine="pyttsx3")
    sp = Speaker(cfg)
    spoken = []

    class Engine:
        voice = "TTS_MS_DE-DE_HEDDA_11.0"

        def getProperty(self, name):
            return self.voice if name == "voice" else [SimpleNamespace(id="TTS_MS_ES-ES_HELENA_11.0", languages=[])]

        def setProperty(self, _name, value): self.voice = value
        def say(self, text): spoken.append((text, self.voice))
        def runAndWait(self): pass

    sp._pyttsx = Engine()
    assert sp.say("Hola", lang="es-ES") is True
    assert sp.say("Ciao", lang="it-IT") is False
    assert sp.say("Hallo") is True
    assert spoken == [("Hola", "TTS_MS_ES-ES_HELENA_11.0"), ("Hallo", "TTS_MS_DE-DE_HEDDA_11.0")]


@pytest.mark.parametrize("ident, languages, lang, expected", [
    (r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices\Tokens\TTS_MS_ES-ES_HELENA_11.0", [], "es-ES", True),
    (r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices\Tokens\TTS_MS_DE-DE_HEDDA_11.0", [], "es-ES", False),
    ("com.apple.voice.compact.it-IT.Alice", ["it_IT"], "it-IT", True),
    ("roa/fr", [b"\x05fr"], "fr-FR", True),
])
def test_voice_matches(ident, languages, lang, expected):
    assert voice_matches(SimpleNamespace(id=ident, languages=languages), lang) is expected
