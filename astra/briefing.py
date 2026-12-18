"""Tages-Briefing: „Astra, gib mir ein Briefing“ – ohne Sprachmodell.

Sammelt, was ASTRA ohnehin abrufen kann, parallel ein und zeigt es als Karten im
Recherche-Dashboard. Dazu ein kurzer, vorlesbarer Überblick:

  - Begrüßung mit Datum
  - Wetter jetzt und heute, Temperaturen der nächsten Tage (open-meteo.com)
  - Termine heute (sonst: der nächste Termin)          – Nextcloud-Kalender
  - Aufgaben, die heute fällig oder überfällig sind     – Nextcloud-Aufgaben
  - Erinnerungen und Timer für heute                    – ASTRA selbst
  - ungelesene E-Mails (Anzahl und Absender)            – ASTRAs Postfach
  - Schlagzeilen aus einem RSS-Feed (Standard: tagesschau.de)

Was nicht eingerichtet ist (z. B. kein Postfach), fällt einfach weg. Gemini wird
nicht gebraucht: schnell, kostet keine Anfragen und klappt auch bei vollem Limit.

Einstellungen in config.yaml unter `briefing:` (siehe dort).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Callable

from .config import Config

log = logging.getLogger("astra.briefing")

WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
          "Oktober", "November", "Dezember"]
SHORT_DAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

DEFAULT_FEED = "https://www.tagesschau.de/xml/rss2/"

# Ganze Sätze, die ein Briefing anfordern (Aktivierungswort und Füllwörter davor sind erlaubt)
_LEAD = (r"^(?:(?:hey|hallo|ok|okay|guten morgen|morgen|moin)[\s,]+)?(?:astra[\s,]+)?"
         r"(?:(?:kannst du|könntest du|würdest du)\s+(?:mir\s+)?|bitte\s+|mal\s+|jetzt\s+)*")
_PATTERNS = [
    _LEAD + r"(?:gib|mach|erstell|zeig|hol)\w*\s+(?:mir\s+|uns\s+)?(?:bitte\s+|mal\s+)*"
            r"(?:ein(?:en)?|das|mein(?:en)?|dein|den|die)?\s*(?:kurzes\s+|kurzen\s+)?"
            r"(?:tages|morgen|abend)?-?(?:briefing|überblick|ueberblick|bericht|lagebericht|zusammenfassung)"
            r"(?:\s+(?:für\s+)?(?:heute|den tag))?(?:\s+bitte)?$",
    _LEAD + r"(?:mein\s+|das\s+|ein\s+)?(?:tages|morgen|abend)?-?briefing(?:\s+bitte)?$",
    _LEAD + r"(?:tages|morgen)(?:überblick|ueberblick|bericht)(?:\s+bitte)?$",
    _LEAD + r"was\s+(?:steht|liegt|gibt'?s|gibt es)\s+(?:bei mir\s+)?heute\s+(?:so\s+)?(?:alles\s+)?an$",
    _LEAD + r"was\s+(?:steht|liegt)\s+(?:heute\s+)?(?:bei mir\s+)?(?:so\s+)?(?:alles\s+)?an\s+heute$",
    _LEAD + r"wie\s+sieht\s+(?:mein|der|unser)\s+tag\s+(?:heute\s+)?aus$",
    _LEAD + r"was\s+(?:habe|hab)\s+ich\s+heute\s+(?:so\s+)?(?:alles\s+)?(?:vor|an)$",
]
_COMPILED = [re.compile(p, re.IGNORECASE) for p in _PATTERNS]


def match_briefing(text: str) -> bool:
    """True, wenn der ganze Satz ein Briefing anfordert."""
    t = re.sub(r"\s+", " ", (text or "").strip()).strip(" ?!.,")
    return bool(t) and len(t) <= 90 and any(p.match(t) for p in _COMPILED)


def _greeting(now: datetime) -> str:
    h = now.hour
    return "Guten Morgen" if 4 <= h < 11 else "Hallo" if h < 17 else "Guten Abend" if h < 23 else "Hallo"


def _date_text(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]}, der {d.day}. {MONTHS[d.month - 1]}"


def _parse_dt(text: str) -> datetime | None:
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%Y"):
        try:
            return datetime.strptime(str(text), fmt)
        except (TypeError, ValueError):
            continue
    return None


def _num(value: Any) -> str:
    try:
        return str(round(float(value)))
    except (TypeError, ValueError):
        return "?"


def _sender(raw: str) -> str:
    """„Max Muster <max@x.de>“ -> „Max Muster“ (Adresse nur, wenn kein Name da ist)."""
    raw = str(raw or "").strip()
    m = re.match(r'^\s*"?([^"<]+?)"?\s*<[^>]+>\s*$', raw)
    return (m.group(1) if m else raw).strip()[:40] or "Unbekannt"


def _clock(dt: datetime | None) -> str:
    """Uhrzeit zum Vorlesen: „10 Uhr“, „10:30 Uhr“."""
    if dt is None:
        return "?"
    return f"{dt.hour} Uhr" if dt.minute == 0 else f"{dt.hour}:{dt.minute:02d} Uhr"


def _join(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " und " + items[-1]


class Briefing:
    """Sammelt die Daten über die vorhandenen Werkzeuge und füllt das Dashboard."""

    def __init__(self, config: Config, research: Any, registry: Any,
                 fetch: Callable[[str], bytes] | None = None) -> None:
        self.config = config
        self.research = research            # ResearchManager (Dashboard, Verlauf)
        self.registry = registry            # ToolRegistry mit Wetter, Kalender, Mail …
        self._fetch = fetch or self._http_get
        self._last = 0.0
        self._lock = threading.Lock()

    @property
    def settings(self) -> dict[str, Any]:
        return self.config.section("briefing")

    def match(self, text: str) -> bool:
        return bool(self.settings.get("aktiv", True)) and match_briefing(text)

    # ----------------------------------------------------------- Datenquellen
    def _tool(self, name: str, **data: Any) -> Any:
        """Werkzeug ausführen und JSON-Ergebnis zurückgeben (None, wenn nicht vorhanden/Fehler)."""
        if name not in self.registry.names():
            return None
        out, is_error = self.registry.execute(name, data)
        if is_error:
            log.info("Briefing: %s fehlgeschlagen: %s", name, out[:200])
            return None
        try:
            return json.loads(out)
        except (TypeError, ValueError):
            return out

    @staticmethod
    def _http_get(url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "ASTRA-Briefing/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310 – feste https-Adresse aus der Config
            return resp.read(2_000_000)

    def _weather(self) -> Any:
        return self._tool("get_weather", days=4)

    def _events(self) -> dict[str, Any]:
        today = self._tool("list_events", days=1)
        out: dict[str, Any] = {"heute": today}
        if today is not None and not isinstance((today or {}).get("daten"), list):
            out["naechster"] = self._tool("next_event")
        return out

    def _tasks(self) -> Any:
        return self._tool("list_tasks")

    def _reminders(self) -> Any:
        return self._tool("list_reminders")

    def _mails(self) -> Any:
        return self._tool("list_mails", days=int(self.settings.get("mail_tage", 3)), unread_only=True, limit=10)

    def _news(self) -> list[str] | None:
        url = str(self.settings.get("nachrichten_feed", DEFAULT_FEED) or "").strip()
        n = int(self.settings.get("nachrichten_anzahl", 3) or 0)
        if not url or n <= 0 or not url.startswith(("https://", "http://")):
            return None
        root = ET.fromstring(self._fetch(url))
        titles = [(item.findtext("title") or "").strip() for item in root.iter("item")]
        if not titles:  # Atom-Feed
            ns = "{http://www.w3.org/2005/Atom}"
            titles = [(e.findtext(f"{ns}title") or "").strip() for e in root.iter(f"{ns}entry")]
        return [re.sub(r"\s+", " ", t)[:160] for t in titles if t][:n]

    def collect(self) -> dict[str, Any]:
        """Alle Quellen gleichzeitig abfragen; jede darf scheitern, ohne die anderen zu stören."""
        jobs = {"wetter": self._weather, "termine": self._events, "aufgaben": self._tasks,
                "erinnerungen": self._reminders, "mails": self._mails, "nachrichten": self._news}
        wanted = self.settings.get("inhalte")
        if isinstance(wanted, list) and wanted:
            jobs = {k: v for k, v in jobs.items() if k in [str(w).lower() for w in wanted]}
        data: dict[str, Any] = {}
        with ThreadPoolExecutor(max_workers=len(jobs) or 1) as pool:
            futures = {k: pool.submit(f) for k, f in jobs.items()}
            for key, fut in futures.items():
                try:
                    data[key] = fut.result(timeout=20)
                except Exception as exc:  # noqa: BLE001 – eine Quelle darf ausfallen
                    log.info("Briefing: %s nicht verfügbar: %s", key, exc)
                    data[key] = None
        return data

    # ------------------------------------------------------------- Aufbereiten
    def build(self, data: dict[str, Any], now: datetime | None = None) -> tuple[list[dict], str]:
        """Karten fürs Dashboard und den vorlesbaren Text."""
        now = now or datetime.now()
        today = now.date()
        blocks: list[dict] = []
        spoken = [f"{_greeting(now)}! Heute ist {_date_text(today)}."]

        # Wetter
        w = data.get("wetter")
        if isinstance(w, dict) and "jetzt" in w:
            cur, days = w["jetzt"], w.get("vorhersage") or []
            first = days[0] if days else {}
            ort = str(w.get("ort", "")).split(",")[0]
            lines = [f"Heute {_num(first.get('min_c'))} bis {_num(first.get('max_c'))} °C, "
                     f"Regen {_num(first.get('regen_wahrscheinlichkeit'))} %, Wind {_num(cur.get('wind_kmh'))} km/h."]
            if len(days) > 1:
                lines.append(f"Morgen: {days[1].get('wetter', '')}, {_num(days[1].get('min_c'))} bis "
                             f"{_num(days[1].get('max_c'))} °C.")
            blocks.append({"art": "zahl", "label": "WETTER", "titel": f"{ort} – {cur.get('wetter', '')}",
                           "wert": f"{_num(cur.get('temperatur_c'))} °C", "text": "\n".join(lines)})
            if len(days) >= 3:
                labels = []
                for d in days:
                    dt = _parse_dt(".".join(reversed(str(d.get("datum", "")).split("-"))))
                    labels.append("Heute" if dt and dt.date() == today else SHORT_DAYS[dt.weekday()] if dt else "?")
                blocks.append({"art": "diagramm", "label": "WETTER", "titel": "Höchstwerte der nächsten Tage",
                               "labels": labels, "werte": [d.get("max_c") for d in days], "einheit": "°C",
                               "text": "Tageshöchsttemperaturen (open-meteo.com)"})
            regen = first.get("regen_wahrscheinlichkeit")
            rain = ""
            try:
                if float(regen) >= 50:
                    rain = f", Regenrisiko {_num(regen)} Prozent – nimm lieber einen Schirm mit"
            except (TypeError, ValueError):
                pass
            spoken.append(f"In {ort} sind es gerade {_num(cur.get('temperatur_c'))} Grad, "
                          f"{str(cur.get('wetter', '')).lower()}, heute bis {_num(first.get('max_c'))} Grad{rain}.")

        # Termine
        ev = data.get("termine")
        if isinstance(ev, dict) and isinstance(ev.get("heute"), dict):
            items = ev["heute"].get("daten")
            items = items if isinstance(items, list) else []
            lines, said = [], []
            for e in items:
                start = _parse_dt(e.get("beginn", ""))
                if e.get("ganztaegig"):
                    lines.append(f"ganztägig · {e.get('titel', '')}")
                    said.append(f"ganztägig {e.get('titel', '')}")
                else:
                    t = start.strftime("%H:%M") if start else "?"
                    lines.append(f"{t}–{e.get('ende', '')} · {e.get('titel', '')}")
                    said.append(f"um {_clock(start)} {e.get('titel', '')}")
            nxt = (ev.get("naechster") or {}).get("daten") if isinstance(ev.get("naechster"), dict) else None
            if items:
                spoken.append(f"Du hast heute {'einen Termin' if len(items) == 1 else f'{len(items)} Termine'}: "
                              f"{_join(said[:4])}{' und weitere' if len(said) > 4 else ''}.")
                titel = f"{len(items)} {'Termin' if len(items) == 1 else 'Termine'} heute"
            else:
                titel = "Heute keine Termine"
                if isinstance(nxt, dict):
                    lines.append(f"Nächster Termin: {nxt.get('wochentag', '')} {nxt.get('beginn', '')} · "
                                 f"{nxt.get('titel', '')}")
                    spoken.append(f"Heute hast du keine Termine. Der nächste ist {nxt.get('titel', '')} am "
                                  f"{nxt.get('wochentag', '')} {nxt.get('beginn', '')}.")
                else:
                    spoken.append("Heute hast du keine Termine.")
            blocks.append({"art": "text", "label": "KALENDER", "titel": titel,
                           "text": "\n".join(lines) or "Der Tag ist frei."})

        # Aufgaben
        tk = data.get("aufgaben")
        if isinstance(tk, dict):
            items = tk.get("daten") if isinstance(tk.get("daten"), list) else []
            overdue, due_today, rest = [], [], 0
            for t in items:
                due = _parse_dt(t.get("faellig", ""))
                if due and due.date() < today:
                    overdue.append(t)
                elif due and due.date() == today:
                    due_today.append(t)
                else:
                    rest += 1
            lines = [f"⚠ {t.get('titel', '')} (seit {t.get('faellig', '')})" for t in overdue[:5]]
            lines += [f"• {t.get('titel', '')}" + (f" ({_parse_dt(t['faellig']).strftime('%H:%M')})"
                      if ":" in str(t.get("faellig", "")) else "") for t in due_today[:6]]
            if rest:
                lines.append(f"Dazu {rest} weitere offene {'Aufgabe' if rest == 1 else 'Aufgaben'}.")
            n = len(overdue) + len(due_today)
            blocks.append({"art": "text", "label": "AUFGABEN",
                           "titel": f"{n} heute fällig" if n else "Nichts fällig",
                           "text": "\n".join(lines) or "Keine offenen Aufgaben."})
            if len(due_today) == 1:
                text = f"Heute fällig ist „{due_today[0].get('titel', '')}“"
            elif due_today:
                text = f"{len(due_today)} Aufgaben sind heute fällig, darunter „{due_today[0].get('titel', '')}“"
            else:
                text = ""
            if overdue:
                one = len(overdue) == 1
                what = f"„{overdue[0].get('titel', '')}“" if one else f"{len(overdue)} Aufgaben"
                verb = "ist" if one else "sind"
                text = f"{text}, außerdem {verb} {what} überfällig" if text else f"{what} {verb} überfällig"
                text = text[0].upper() + text[1:] if text[0] != "„" else text
            if text:
                spoken.append(text + ".")

        # Erinnerungen (nur heute)
        rem = data.get("erinnerungen")
        if isinstance(rem, list):
            todays = []
            for r in rem:
                if not isinstance(r, dict):
                    continue
                due = _parse_dt(r.get("faellig", ""))
                if due and due.date() == today and due >= now - timedelta(minutes=1):
                    todays.append((due, str(r.get("nachricht", ""))))
            todays.sort()
            if todays:
                blocks.append({"art": "text", "label": "ERINNERUNGEN", "titel": "Heute noch",
                               "text": "\n".join(f"{d:%H:%M} · {m}" for d, m in todays[:8])})
                d, m = todays[0]
                spoken.append(f"Ich erinnere dich um {_clock(d)} an: {m}."
                              + (f" Und an {len(todays) - 1} weitere Dinge." if len(todays) > 1 else ""))

        # Mails
        ml = data.get("mails")
        if isinstance(ml, dict):
            items = ml.get("mails") if isinstance(ml.get("mails"), list) else []
            if items:
                senders = list(dict.fromkeys(_sender(m.get("von", "")) for m in items))
                blocks.append({"art": "text", "label": "POSTFACH",
                               "titel": f"{len(items)} ungelesene {'Mail' if len(items) == 1 else 'Mails'}",
                               "text": "\n".join(f"{_sender(m.get('von', ''))} – {str(m.get('betreff', ''))[:90]}"
                                                 for m in items[:6])})
                spoken.append(f"Du hast {'eine ungelesene Mail' if len(items) == 1 else f'{len(items)} ungelesene Mails'}"
                              f", {'von' if len(senders) == 1 else 'unter anderem von'} {_join(senders[:2])}.")
            else:
                blocks.append({"art": "text", "label": "POSTFACH", "titel": "Keine neuen Mails",
                               "text": "Alles gelesen."})

        # Nachrichten
        news = data.get("nachrichten")
        if isinstance(news, list) and news:
            blocks.append({"art": "text", "label": "NACHRICHTEN", "titel": "Schlagzeilen",
                           "text": "\n".join(f"• {t}" for t in news)})
            spoken.append(f"Und in den Nachrichten: {news[0]}.")

        if len(spoken) == 1:
            spoken.append("Mehr kann ich dir gerade nicht sagen – Kalender, Aufgaben und Postfach "
                          "sind nicht eingerichtet.")
        return blocks, " ".join(spoken)

    # ---------------------------------------------------------------- Ablauf
    def show(self, speak: bool = True, now: datetime | None = None) -> dict[str, Any]:
        """Briefing holen, im Dashboard zeigen und {"fazit", "karten"} zurückgeben.
        speak=False: kein Fazit im Dashboard (die Antwort kommt dann vom Sprachmodell)."""
        with self._lock:   # doppelt ausgelöst (z. B. Modell ruft das Werkzeug zweimal) -> einmal
            if not speak and time.time() - self._last < 20:
                return {"fazit": "", "karten": -1}
            self._last = time.time()
        now = now or datetime.now()
        if self.research is None:           # ohne HUD (Konsole, Sprachmodus): nur der Text
            blocks, fazit = self.build(self.collect(), now)
            return {"fazit": fazit, "karten": 0}
        job = self.research.open_view(f"Briefing {now:%d.%m.%Y}", titel=f"BRIEFING · {now:%d.%m.}", art="briefing")
        self.research.view_status(job, "Sammle Wetter, Termine, Aufgaben und Mails", 0.2)
        blocks, fazit = self.build(self.collect(), now)
        for b in blocks:
            self.research.view_block(job, b)
        self.research.view_done(job, fazit if speak else "")
        return {"fazit": fazit, "karten": len(blocks)}


def create_briefing(config: Config, research: Any, registry: Any) -> Briefing | None:
    if registry is None or not config.section("briefing").get("aktiv", True):
        return None
    return Briefing(config, research, registry)
