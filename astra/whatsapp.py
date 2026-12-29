"""WhatsApp-Nachrichten vorbereiten – ganz ohne KI-Modell.

„Schreibe eine WhatsApp an Anna: Dein 3D-Druck ist fertig“ wertet ASTRA selbst aus, sucht die
Nummer in einer lokalen Datei und öffnet WhatsApp Desktop mit dem fertigen Text im richtigen
Chat. Abgeschickt wird erst, wenn du dort Enter drückst.

Damit Gemini/Claude weder Text noch Kontakte sehen:
  - Kein Werkzeug in der Registry: Das Modell weiß von der Funktion nichts.
  - JEDER Satz, in dem WhatsApp vorkommt, wird hier beantwortet und nie weitergereicht –
    auch wenn er nicht verstanden wurde. Dasselbe gilt für die Antwort auf eine Rückfrage.
  - Antworten enthalten weder Namen noch Text (die Sprachausgabe kann online sein).
  - Im Log steht nur, dass eine Nachricht vorbereitet wurde.
  - Die Kontaktdatei ist für ASTRAs Datei-Werkzeuge gesperrt (tools/builtin.py).
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import yaml

from .config import Config
from .log import audit

log = logging.getLogger("astra.whatsapp")

CONTACTS_FILE = "data/whatsapp_kontakte.yaml"
PENDING_SECONDS = 120
MAX_URL = 2000   # Windows nimmt keine längeren Links an

TEMPLATE = """\
# WhatsApp-Kontakte für ASTRA – bleibt auf diesem Rechner (wird nie hochgeladen, die KI sieht sie nicht).
# Pro Zeile:  Name: Nummer      (Zeilen mit # am Anfang werden ignoriert)
# Anna: +49 171 1234567
# Max Mustermann: 0171 7654321
"""

# Auch die Schreibweisen der Spracherkennung: "Whats App", "What's App", "WhatsApps", "Whatsup"
_WA = r"\bwh?at['’`]?s(?:[\s-]*app|up|[\s-]*ab\b)s?"
_WA_MSG = _WA + r"(?:[\s-]*nachricht)?\b"
_LEAD = (r"^\W*(?:(?:hey|hei|hi|hallo|ok|okay)\W+)?(?:(?:astrah?|aster|astro|estra|austra)\W+)?"
         r"(?:(?:bitte|mal|kannst\s+du|könntest\s+du)\s+)*")
_VERB = r"(?:schreib(?:e|en|st)?|(?:ver)?schick(?:e|en|st)?|(?:ver)?send(?:e|en|est)?|mach(?:e)?|sag(?:e|en)?)"
_FILL = r"(?:\s+(?:bitte|mal|doch|kurz|schnell))*"
_ART = r"(?:eine|ne|'ne|die)"

_MENTION = re.compile(_WA, re.IGNORECASE)
_INTENT = re.compile(r"\b(?:schreib|(?:ver)?schick|(?:ver)?send|sag|nachricht|teil)", re.IGNORECASE)
_OPEN = re.compile(rf"{_LEAD}(?:öffne|starte|mach)\s+(?:mir\s+)?(?:mal\s+|bitte\s+)*{_WA}(?:\s+auf)?"
                   r"(?:\s+bitte)?\W*$", re.IGNORECASE)
# "Schreibe eine WhatsApp an Anna: …"  /  "WhatsApp an Anna: …"
_TO_FIRST = re.compile(rf"{_LEAD}(?:{_VERB}{_FILL}\s+)?(?:{_ART}\s+)?(?:kurze\s+)?{_WA_MSG}"
                       r"\s+(?:an|für)\s+(?P<rest>.+)$", re.IGNORECASE | re.DOTALL)
# "Schick Anna eine WhatsApp, …"  /  "Schreib an Anna per WhatsApp: …"
_NAME_FIRST = re.compile(rf"{_LEAD}{_VERB}{_FILL}\s+(?:an\s+)?(?P<name>[^:,.!?]{{1,50}}?){_FILL}"
                         rf"\s+(?:{_ART}|per|über|auf|via|mit|in)\s+(?:kurze\s+)?{_WA_MSG}(?P<rest>.*)$",
                         re.IGNORECASE | re.DOTALL)
_ARTICLE = re.compile(r"^(?:(?:an|für)\s+)?(?:(?:den|die|dem|der|meine[nmr]?|mein)\s+)?", re.IGNORECASE)
_CANCEL = re.compile(r"^\W*(?:(?:hey\s+)?astra\W+)?(?:abbrechen|abbruch|brich\s+ab|vergiss\s+es|stopp?|nein|"
                     r"egal|doch\s+nicht)(?:\s+(?:bitte|danke))?\W*$", re.IGNORECASE)

EXAMPLE = "„Schreibe eine WhatsApp an“, dann den Namen und den Text"
ASK_NAME = "An wen soll die WhatsApp gehen? Du kannst auch „abbrechen“ sagen."
ASK_TEXT = "Was soll in der WhatsApp stehen? Du kannst auch „abbrechen“ sagen."


class WhatsAppError(RuntimeError):
    pass


def mentions(text: str) -> bool:
    return bool(_MENTION.search(text or ""))


# ------------------------------------------------------------------ Kontakte
def normalize_number(raw: str, country: str = "49") -> str:
    """"0171 123-4567" -> "491711234567" (so will es WhatsApp). Leer, wenn ungültig."""
    value = str(raw).strip().replace("(0)", "")
    if re.search(r"[^\d\s+()/.\-]", value):
        return ""
    digits = re.sub(r"\D", "", value)
    if not value.startswith("+"):
        if digits.startswith("00"):
            digits = digits[2:]
        elif digits.startswith("0"):
            digits = country + digits[1:]
    return digits if 8 <= len(digits) <= 15 and not digits.startswith("0") else ""


def load_contacts(path: Path, country: str = "49") -> dict[str, str]:
    """Liest Name -> Nummer. Fehlt die Datei, wird eine Vorlage angelegt."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TEMPLATE, encoding="utf-8")
    try:
        # BaseLoader: alles bleibt Text – sonst würde aus 0171… eine (oktale) Zahl
        data = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=yaml.BaseLoader)
    except (yaml.YAMLError, UnicodeDecodeError, OSError):
        raise WhatsAppError(f"Die Kontaktdatei {CONTACTS_FILE} ist nicht lesbar. "
                            "Pro Zeile bitte „Name: Nummer“ eintragen.") from None
    if data and not isinstance(data, dict):
        raise WhatsAppError(f"In {CONTACTS_FILE} bitte pro Zeile „Name: Nummer“ eintragen.")
    if not data:
        raise WhatsAppError(f"Es sind noch keine WhatsApp-Kontakte eingetragen. Trage sie in {CONTACTS_FILE} "
                            "ein, pro Zeile „Name: Nummer“.")
    return {" ".join(str(name).split()): normalize_number(str(number), country) for name, number in data.items()}


def _starts_with(text: str, name: str) -> bool:
    return bool(re.match(re.escape(name) + r"(?!\w)", text, re.IGNORECASE))


def split_contact(rest: str, contacts: dict[str, str]) -> tuple[list[str], str]:
    """Trennt "Anna, dein Druck ist fertig" in passende Kontakte und Text.

    Der längste volle Name gewinnt, sonst zählt der Vorname. Mehrere Treffer = nicht eindeutig."""
    rest = " ".join(rest.split())
    # Mit Doppelpunkt ist klar, wo der Name endet: "Anna Schmidt: …" darf nicht bei "Anna Müller" landen
    colon = re.search(r":(?!\d)", rest)
    explicit = bool(colon) and len(rest[:colon.start()].split()) <= 4 and not re.search(r"[,.!?]", rest[:colon.start()])
    for candidate in dict.fromkeys((rest, _ARTICLE.sub("", rest, count=1))):
        full = sorted((n for n in contacts if _starts_with(candidate, n)), key=len, reverse=True)
        if full:
            hits, used = full[:1], len(full[0])
        else:
            hits = [n for n in contacts if _starts_with(candidate, n.split()[0])]
            used = len(hits[0].split()[0]) if hits else 0
        if hits and (not explicit or not candidate[used:candidate.index(":", 0)].strip()):
            return hits, clean_message(candidate[used:])
    return [], clean_message(rest[colon.end():]) if explicit else ""


def clean_message(text: str) -> str:
    text = re.sub(r"^[\s,:;.!–-]+", "", text)
    text = re.sub(r"^(?:mit\s+(?:dem\s+)?(?:text|inhalt)|und\s+(?:schreib|sag)e?(?:\s+(?:ihm|ihr))?)\b[\s,:;.–-]*", "",
                  text, flags=re.IGNORECASE)
    text = text.strip()
    if len(text) > 1 and text[0] in "\"„“”»«'" and text[-1] in "\"„“”»«'":
        text = text[1:-1].strip()
    return text[:1].upper() + text[1:] if re.search(r"\w", text) else ""


# ------------------------------------------------------------------- Öffnen
def open_link(url: str) -> None:
    """Übergibt den whatsapp://-Link ans Betriebssystem (ohne Shell)."""
    try:
        if sys.platform == "win32":
            os.startfile(url)  # type: ignore[attr-defined]  # noqa: S606
            return
        cmd = "open" if sys.platform == "darwin" else "xdg-open"
        ok = subprocess.run([cmd, url], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        raise WhatsAppError("WhatsApp ließ sich nicht öffnen. Ist WhatsApp Desktop auf diesem Rechner "
                            "installiert und angemeldet?") from None


class WhatsApp:
    """Ein Objekt pro Gespräch – merkt sich eine offene Rückfrage."""

    def __init__(self, config: Config, opener: Callable[[str], Any] = open_link,
                 clock: Callable[[], float] = time.monotonic) -> None:
        settings = config.section("whatsapp")
        self.enabled = bool(settings.get("enabled", True))
        self.country = re.sub(r"\D", "", str(settings.get("landesvorwahl", "49"))) or "49"
        self.path = config.resolve_path(CONTACTS_FILE)
        self._open = opener
        self._clock = clock
        self.reset()

    def reset(self) -> None:
        self._waiting = ""        # "" | "name" | "text"
        self._name = ""
        self._text = ""
        self._until = 0.0

    def handles(self, text: str) -> bool:
        """True = dieser Satz darf nicht ans KI-Modell (und nicht im Klartext ins Log)."""
        return self.enabled and (mentions(text) or bool(self._waiting) and self._clock() < self._until)

    def handle(self, text: str) -> str:
        try:
            return self._handle(text)
        except WhatsAppError as exc:
            self.reset()
            audit("whatsapp", {}, "fehler")
            return str(exc)
        except Exception as exc:  # noqa: BLE001 – kein Traceback: er könnte Name oder Text enthalten
            self.reset()
            log.error("WhatsApp fehlgeschlagen (%s)", type(exc).__name__)
            return "Die WhatsApp konnte nicht vorbereitet werden."

    def _handle(self, text: str) -> str:
        text = text.strip()
        waiting = self._waiting if self._clock() < self._until else ""
        name, message = self._name, self._text
        self.reset()

        if waiting and _CANCEL.match(text):
            return "Okay, keine WhatsApp."
        if mentions(text):
            if _OPEN.match(text):
                self._open("whatsapp://")
                return "WhatsApp ist offen."
            first = _TO_FIRST.match(text)
            by_name = None if first else _NAME_FIRST.match(text)
            if first:
                return self._resolve(first["rest"], "")
            if by_name:
                # Doppelpunkt: hier steht fest, wo der Name aufhört
                return self._resolve(by_name["name"] + ":", clean_message(by_name["rest"]))
            if _INTENT.search(text):
                return self._ask("name")
            return f"Sätze mit WhatsApp gebe ich nicht an die KI weiter. Zum Schreiben sage {EXAMPLE}."
        if waiting == "text":
            return self._prepare(name, clean_message(text))
        return self._resolve(text, message)

    def _ask(self, what: str, name: str = "", text: str = "", question: str = "") -> str:
        self._waiting, self._name, self._text = what, name, text
        self._until = self._clock() + PENDING_SECONDS
        return question or (ASK_NAME if what == "name" else ASK_TEXT)

    def _resolve(self, rest: str, message: str) -> str:
        hits, found = split_contact(rest, load_contacts(self.path, self.country))
        message = found or message
        if not hits:
            return self._ask("name", text=message, question="Diesen Namen finde ich nicht in deinen "
                             "WhatsApp-Kontakten. An wen soll sie gehen? Oder sage „abbrechen“.")
        if len(hits) > 1:
            return self._ask("name", text=message, question="Dazu passen mehrere Kontakte. "
                             "Wie ist der ganze Name? Oder sage „abbrechen“.")
        return self._prepare(hits[0], message)

    def _prepare(self, name: str, message: str) -> str:
        number = load_contacts(self.path, self.country).get(name, "")
        if not number:
            raise WhatsAppError(f"Die Nummer dieses Kontakts in {CONTACTS_FILE} ist ungültig.")
        if not message:
            return self._ask("text", name=name)
        url = f"whatsapp://send?phone={number}&text={urllib.parse.quote(message, safe='')}"
        if len(url) > MAX_URL:
            raise WhatsAppError("Der Text ist zu lang für eine vorbereitete WhatsApp.")
        self._open(url)
        audit("whatsapp", {}, "ok")
        return "Die WhatsApp ist vorbereitet. Prüfe sie kurz und drücke Enter zum Abschicken."
