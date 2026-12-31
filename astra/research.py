"""Recherche-Agent: recherchiert ein Thema im Hintergrund und baut daraus ein Dashboard.

Ablauf einer Recherche (läuft in einem eigenen Thread, ASTRA bleibt ansprechbar):
  1. Plan      – Gemini zerlegt das Thema in Unterfragen und Suchbegriffe für Bilder/Videos.
  2. Suche     – pro Unterfrage eine Gemini-Anfrage mit Google-Suche. Das Ergebnis kommt
                 als "Blöcke" zurück: Textkarten, große Kennzahlen und Balkendiagramme.
  3. Medien    – passende Bilder von Wikimedia Commons (frei, kein Schlüssel nötig) und –
                 falls YOUTUBE_API_KEY gesetzt ist – Videos von YouTube.
  4. Fazit     – kurze, gesprochene Zusammenfassung.

Jeder Schritt wird sofort als Ereignis gemeldet (emit). Das Web-HUD zeigt daraus live die
Recherche-Karte und füllt das Dashboard Block für Block. Ergebnisse werden unter
data/research/ gespeichert und erscheinen im HUD unter "Verlauf".

Ereignisse (alles JSON-fähige dicts):
  {"type": "research_start",  "id", "thema", "titel"}
  {"type": "research_status", "id", "text", "fortschritt", "quellen", "bloecke"}
  {"type": "research_block",  "id", "block": {...}}
  {"type": "research_done",   "id", "fazit", "quellen", "bloecke"}
  {"type": "research_error",  "id", "text"}
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .config import Config

log = logging.getLogger("astra.research")


Emit = Callable[[dict[str, Any]], None]

BLOCK_TYPES = ("text", "zahl", "diagramm", "bild", "video")
_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-z0-9-]{1,40}$")

PLAN_PROMPT = """Du planst eine Recherche für ein Dashboard. Thema: "{thema}"
Heute ist der {heute}.

Liefere:
- "titel": sehr kurzer Anzeigetitel in GROSSBUCHSTABEN (max. 4 Wörter), in der Sprache des Themas
- "unterthemen": genau {anzahl} konkrete, unterschiedliche Rechercherfragen auf Deutsch, die
  zusammen einen guten Überblick geben (aktueller Stand, Zahlen/Marktdaten, wichtigste Akteure
  oder Produkte, Trends, Ausblick – je nach Thema)
- "bildsuche": {bilder} kurze ENGLISCHE Suchbegriffe für passende Fotos (konkrete Dinge,
  Produkte, Orte – keine abstrakten Begriffe)
- "videosuche": {videos} kurze Suchbegriffe für passende YouTube-Videos"""

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "titel": {"type": "string"},
        "unterthemen": {"type": "array", "items": {"type": "string"}},
        "bildsuche": {"type": "array", "items": {"type": "string"}},
        "videosuche": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titel", "unterthemen"],
}

SEARCH_PROMPT = """Recherchiere mit der Google-Suche gründlich diese Frage: "{frage}"
(Teil einer Recherche zum Thema "{thema}", heute ist der {heute}.)

Antworte AUSSCHLIESSLICH mit einem JSON-Objekt (kein Text davor oder danach) in dieser Form:
{{"bloecke": [
  {{"art": "text", "label": "KURZES STICHWORT", "titel": "Überschrift", "text": "2–4 Sätze mit konkreten Fakten"}},
  {{"art": "zahl", "label": "KURZES STICHWORT", "titel": "Was die Zahl bedeutet", "wert": "≈20 Mio.", "text": "1–2 Sätze Kontext und Quelle"}},
  {{"art": "diagramm", "label": "KURZES STICHWORT", "titel": "Diagrammtitel", "labels": ["A", "B", "C"], "werte": [12.5, 8, 3], "einheit": "Mio. Stück", "text": "1 Satz: was gezeigt wird und woher die Zahlen stammen"}}
]}}

Regeln:
- 1 bis 3 Blöcke. Immer mindestens einen "text"-Block.
- "zahl" nur für eine einzelne, wirklich aussagekräftige Kennzahl aus den Suchergebnissen.
- "diagramm" nur, wenn du mindestens 3 vergleichbare Zahlen mit derselben Einheit gefunden hast.
- Nur Zahlen verwenden, die in den Suchergebnissen stehen – nichts schätzen oder erfinden.
  Schätzungen der Quellen als solche kennzeichnen.
- Sprache: Deutsch. Kurz und dicht, wie auf einem Lagebildschirm."""

SPAR_PROMPT = """Recherchiere mit der Google-Suche das Thema "{thema}" für ein Dashboard.
Heute ist der {heute}. Decke in EINER Antwort mehrere Blickwinkel ab (aktueller Stand,
Zahlen/Marktdaten, wichtigste Akteure oder Produkte, Trends, Ausblick – je nach Thema).

Antworte AUSSCHLIESSLICH mit einem JSON-Objekt (kein Text davor oder danach) in dieser Form:
{{"titel": "KURZER TITEL",
  "bloecke": [
    {{"art": "text", "label": "KURZES STICHWORT", "titel": "Überschrift", "text": "2–4 Sätze mit konkreten Fakten"}},
    {{"art": "zahl", "label": "KURZES STICHWORT", "titel": "Was die Zahl bedeutet", "wert": "≈20 Mio.", "text": "1–2 Sätze Kontext und Quelle"}},
    {{"art": "diagramm", "label": "KURZES STICHWORT", "titel": "Diagrammtitel", "labels": ["A", "B", "C"], "werte": [12.5, 8, 3], "einheit": "Mio. Stück", "text": "1 Satz: was gezeigt wird und woher die Zahlen stammen"}}
  ],
  "bildsuche": ["english search term", "..."],
  "videosuche": ["Suchbegriff", "..."],
  "fazit": "2–3 natürlich gesprochene Sätze als Zusammenfassung (wird vorgelesen: keine Listen, kein Markdown)"}}

Regeln:
- "titel": sehr kurz, GROSSBUCHSTABEN, max. 4 Wörter.
- {anzahl} bis {max_bloecke} Blöcke, davon mindestens {anzahl} "text"-Blöcke zu verschiedenen Blickwinkeln.
- "zahl" nur für wirklich aussagekräftige Kennzahlen aus den Suchergebnissen.
- "diagramm" nur, wenn du mindestens 3 vergleichbare Zahlen mit derselben Einheit gefunden hast.
- Nur Zahlen verwenden, die in den Suchergebnissen stehen – nichts schätzen oder erfinden.
- "bildsuche": {bilder} kurze ENGLISCHE Suchbegriffe für passende Fotos (konkrete Dinge,
  Produkte, Orte – keine abstrakten Begriffe). "videosuche": {videos} kurze Suchbegriffe für YouTube.
- Sprache: Deutsch (außer bildsuche). Kurz und dicht, wie auf einem Lagebildschirm."""

SUMMARY_PROMPT = """Hier sind die Ergebnisse einer Recherche zum Thema "{thema}":

{inhalt}

Fasse das Wichtigste in 2–3 natürlich gesprochenen Sätzen auf Deutsch zusammen (wird
vorgelesen: keine Listen, kein Markdown, Zahlen so, wie man sie spricht)."""


# ---------------------------------------------------------------------- Helfer
def _now_text() -> str:
    return datetime.now().strftime("%d.%m.%Y")


def _slug(text: str) -> str:
    text = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40] or "recherche"


def parse_json_text(text: str) -> Any:
    """Holt ein JSON-Objekt aus Modelltext (auch mit ```json-Zäunen oder Text drumherum)."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise


def _clip(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _clip_lines(value: Any, limit: int) -> str:
    """Wie _clip, aber Zeilenumbrüche (Absätze, Listen) bleiben erhalten."""
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in str(value or "").split("\n")]
    text = "\n".join(line for line in lines if line)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(".", "").replace(",", ".") if "," in value else value
        match = re.search(r"-?\d+(?:\.\d+)?", cleaned.replace(" ", ""))
        return float(match.group()) if match else None
    return None


def normalize_block(raw: Any) -> dict[str, Any] | None:
    """Prüft einen Block vom Modell und bringt ihn in eine saubere Form.
    Kaputte Diagramme werden zu Textblöcken, Unbrauchbares wird verworfen."""
    if not isinstance(raw, dict):
        return None
    art = str(raw.get("art", "text")).lower().strip()
    block: dict[str, Any] = {
        "art": art if art in BLOCK_TYPES else "text",
        "label": _clip(raw.get("label"), 40).upper(),
        "titel": _clip(raw.get("titel"), 90),
        "text": _clip(raw.get("text"), 700),
    }
    if block["art"] == "zahl":
        block["wert"] = _clip(raw.get("wert"), 16)
        if not block["wert"]:
            block["art"] = "text"
    elif block["art"] == "diagramm":
        labels = raw.get("labels") if isinstance(raw.get("labels"), list) else []
        werte = raw.get("werte") if isinstance(raw.get("werte"), list) else []
        pairs = [(_clip(l, 24), _number(w)) for l, w in zip(labels, werte)]
        pairs = [(l, w) for l, w in pairs if l and w is not None][:8]
        if len(pairs) >= 2:
            block["labels"] = [p[0] for p in pairs]
            block["werte"] = [p[1] for p in pairs]
            block["einheit"] = _clip(raw.get("einheit"), 30)
        else:
            block["art"] = "text"
    if block["art"] in ("text", "zahl", "diagramm") and not (block["titel"] or block["text"]):
        return None
    # Ganzer Text für die vergrößerte Karte (im Dashboard steht nur ein Auszug)
    full = _clip_lines(raw.get("volltext") or raw.get("text"), 8000)
    if len(full) > len(block["text"]) + 20:
        block["volltext"] = full
    return block


def _block_with_lines(raw: Any) -> dict[str, Any] | None:
    """normalize_block, aber Absätze bleiben (z. B. „Verknüpft mit: …“ in eigener Zeile)."""
    block = normalize_block(raw)
    if block and isinstance(raw, dict):
        lines = [_clip(line, 700) for line in str(raw.get("text") or "").split("\n")]
        if len(lines) > 1:
            block["text"] = (_clip(" ".join(lines), 1200) if sum(map(len, lines)) > 1200
                             else "\n".join(line for line in lines if line))
            if block.get("volltext") and len(block["volltext"]) <= len(block["text"]) + 20:
                block.pop("volltext")
    return block


def _grounding_sources(response: Any) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    for cand in getattr(response, "candidates", None) or []:
        meta = getattr(cand, "grounding_metadata", None)
        for chunk in (getattr(meta, "grounding_chunks", None) or []):
            web = getattr(chunk, "web", None)
            uri = getattr(web, "uri", None) if web else None
            if uri and uri not in seen:
                seen.add(uri)
                sources.append({"titel": getattr(web, "title", "") or "", "url": uri})
    return sources


def _http_json(url: str, timeout: float = 10) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "astra-assistant/0.1 (research dashboard)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_commons_images(term: str, limit: int = 1) -> list[dict[str, Any]]:
    """Sucht frei lizenzierte Fotos auf Wikimedia Commons."""
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"{term} filetype:bitmap", "gsrnamespace": "6", "gsrlimit": "8",
        "prop": "imageinfo", "iiprop": "url|mime|size|extmetadata", "iiurlwidth": "960",
    }
    data = _http_json("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params))
    pages = sorted((data.get("query", {}).get("pages", {}) or {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        if info.get("mime") not in ("image/jpeg", "image/png", "image/webp"):
            continue
        if int(info.get("width", 0)) < 500:
            continue
        meta = info.get("extmetadata", {}) or {}
        artist = re.sub(r"<[^>]+>", "", (meta.get("Artist", {}) or {}).get("value", "")).strip()
        license_name = (meta.get("LicenseShortName", {}) or {}).get("value", "")
        credit = " · ".join(p for p in ("Wikimedia Commons", _clip(artist, 40), license_name) if p)
        out.append({
            "art": "bild",
            "label": "BILD",
            "titel": _clip(re.sub(r"^File:|\.\w+$", "", page.get("title", "")), 80),
            "url": info.get("thumburl") or info.get("url"),
            "text": credit,
            "quellen": [{"titel": "Wikimedia Commons", "url": info.get("descriptionurl", "")}],
        })
        if len(out) >= limit:
            break
    return out


def search_youtube(term: str, api_key: str, limit: int = 1) -> list[dict[str, Any]]:
    """Sucht einbettbare YouTube-Videos (YouTube Data API v3, kostenloser Schlüssel nötig)."""
    params = {
        "part": "snippet", "type": "video", "videoEmbeddable": "true",
        "maxResults": str(limit), "q": term, "key": api_key, "relevanceLanguage": "de",
    }
    data = _http_json("https://www.googleapis.com/youtube/v3/search?" + urllib.parse.urlencode(params))
    out = []
    for item in data.get("items", []):
        vid = (item.get("id") or {}).get("videoId")
        snip = item.get("snippet") or {}
        if not vid:
            continue
        out.append({
            "art": "video",
            "label": "VIDEO",
            "titel": _clip(snip.get("title"), 90),
            "video_id": vid,
            "text": _clip(snip.get("channelTitle"), 60),
            "quellen": [{"titel": "YouTube", "url": f"https://www.youtube.com/watch?v={vid}"}],
        })
    return out


# ---------------------------------------------------------------- Der Agent
class ResearchManager:
    """Startet Recherchen (immer nur eine gleichzeitig) und speichert die Ergebnisse."""

    def __init__(
        self,
        config: Config,
        emit: Emit | None = None,
        client: Any | None = None,
        image_search: Callable[[str, int], list[dict]] = search_commons_images,
        video_search: Callable[[str, str, int], list[dict]] = search_youtube,
        brain: Any | None = None,
    ) -> None:
        self.config = config
        self.emit: Emit = emit or (lambda _p: None)
        self._client = client
        self._image_search = image_search
        self._video_search = video_search
        self._brain = brain             # BrainView (astra/brain_view.py); None = bei Bedarf anlegen
        self._brain_checked = brain is not None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self.current: dict[str, Any] | None = None

    # --------------------------------------------------------- Einstellungen
    @property
    def settings(self) -> dict[str, Any]:
        return self.config.section("research")

    @property
    def models(self) -> list[str]:
        """Reihenfolge der Modelle für Recherchen: research.model, dann research.modelle
        (eigene Liste nur für Recherchen), dann Chat-Modell und Reservemodelle.
        Gerade gesperrte Modelle (Tageslimit, unbekannt) fallen weg."""
        from .gemini_models import chain_for, model_chain
        first = str(self.settings.get("model") or "")
        own = [str(m).strip() for m in (self.settings.get("modelle") or []) if str(m or "").strip()]
        chain = chain_for(self.config, first)
        if not own:
            return chain
        ordered = ([first] if first else []) + own + chain
        return model_chain(ordered[0], ordered)

    @property
    def model(self) -> str:
        return self.models[0]

    @property
    def timeout(self) -> float:
        """Zeitlimit pro Recherche-Anfrage (research.timeout_sekunden, Standard 600).
        Eine Recherche mit Google-Suche und vielen Karten braucht oft mehrere Minuten –
        das Chat-Limit (gemini.timeout_sekunden) wäre dafür zu knapp."""
        try:
            chat = float(self.config.section("gemini").get("timeout_sekunden", 180) or 180)
        except (TypeError, ValueError):
            chat = 180.0
        try:
            wanted = float(self.settings.get("timeout_sekunden") or 600)
        except (TypeError, ValueError):
            wanted = 600.0
        return max(chat, wanted)

    def _budget_seconds(self) -> float:
        """Nach so vielen Sekunden werden keine weiteren Modelle mehr probiert
        (research.max_minuten, Standard 15)."""
        try:
            return max(1.0, float(self.settings.get("max_minuten") or 15)) * 60
        except (TypeError, ValueError):
            return 15 * 60.0

    @property
    def client(self) -> Any:
        if self._client is None:
            from .brain_gemini import make_client
            self._client = make_client(self.config, self.timeout)
        return self._client

    @property
    def folder(self) -> Path:
        return self.config.resolve_path(self.settings.get("path", "data/research"))

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------ Steuerung
    def start(self, thema: str, wait: bool = False) -> dict[str, Any]:
        thema = _clip(thema, 200)
        if not thema:
            raise ValueError("Kein Thema angegeben.")
        with self._lock:
            if self.running and self.current:
                raise RuntimeError(f"Es läuft bereits eine Recherche zu „{self.current['thema']}“.")
            rid = f"{datetime.now():%Y%m%d-%H%M%S}-{_slug(thema)}"
            self.current = {"id": rid, "thema": thema, "titel": thema.upper(), "bloecke": [],
                            "quellen": [], "fazit": "", "start": time.time(), "status": "läuft"}
            self._cancel.clear()
            self._thread = threading.Thread(target=self._run, args=(self.current,), daemon=True,
                                            name=f"research-{rid}")
            self._thread.start()
        if wait:
            self._thread.join()
        return {"id": rid, "thema": thema}

    def stop(self) -> bool:
        if not self.running:
            return False
        self._cancel.set()
        return True

    # ----------------------------------------------- Fertige Daten anzeigen
    # Für Ansichten ohne KI (z. B. Treffer aus ASTRA BRAIN): dasselbe Dashboard, derselbe
    # Verlauf, aber die Daten liefert der Aufrufer selbst.
    def open_view(self, thema: str, titel: str = "", art: str = "ansicht") -> dict[str, Any]:
        thema = _clip(thema, 200)
        slug = _slug(f"{art}-{thema}")[:40].strip("-") or art
        job = {"id": f"{datetime.now():%Y%m%d-%H%M%S}-{slug}", "thema": thema,
               "titel": _clip(titel or thema, 40).upper(), "bloecke": [], "quellen": [], "fazit": "",
               "start": time.time(), "status": "läuft", "art": art}
        self.emit({"type": "research_start", "id": job["id"], "thema": thema, "titel": job["titel"], "art": art})
        return job

    def view_status(self, job: dict[str, Any], text: str, progress: float) -> None:
        self._status(job, text, progress)

    def view_block(self, job: dict[str, Any], raw: dict[str, Any],
                   quellen: list[dict[str, str]] | None = None) -> None:
        block = _block_with_lines(raw)
        if block:
            if quellen:      # Links unten auf der Karte
                block["quellen"] = quellen
                self._add_sources(job, quellen)
            self._add_block(job, block)

    def view_done(self, job: dict[str, Any], fazit: str = "") -> None:
        job["fazit"] = fazit
        job["status"] = "fertig"
        self._save(job)
        self.emit({"type": "research_done", "id": job["id"], "fazit": fazit, "quellen": len(job["quellen"]),
                   "bloecke": len(job["bloecke"]), "status": "fertig"})

    def view_error(self, job: dict[str, Any], text: str) -> None:
        self.emit({"type": "research_error", "id": job["id"], "text": text})

    # --------------------------------------------------------------- Verlauf
    def history(self) -> list[dict[str, Any]]:
        if not self.folder.exists():
            return []
        out = []
        for path in sorted(self.folder.glob("*.json"), reverse=True)[:50]:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            out.append({"id": data.get("id"), "thema": data.get("thema"), "titel": data.get("titel"),
                        "datum": data.get("datum"), "bloecke": len(data.get("bloecke", []))})
        return out

    def load(self, rid: str) -> dict[str, Any] | None:
        if not _ID_RE.match(rid or ""):
            return None
        path = self.folder / f"{rid}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _save(self, job: dict[str, Any]) -> None:
        dauer = round(time.time() - job.get("start", time.time()))
        log.info("Recherche „%s“: %s nach %s s – %s Karten, %s Quellen", job.get("thema", ""),
                 job.get("status", "?"), dauer, len(job.get("bloecke", [])), len(job.get("quellen", [])))
        self._save_file(job)

    def _save_file(self, job: dict[str, Any]) -> None:
        if not job["bloecke"]:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        data = {k: job[k] for k in ("id", "thema", "titel", "bloecke", "quellen", "fazit", "status")}
        data["datum"] = datetime.now().strftime("%d.%m.%Y %H:%M")
        (self.folder / f"{job['id']}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    # ------------------------------------------------------------ Ablauf
    def _status(self, job: dict[str, Any], text: str, progress: float) -> None:
        job["_fortschritt"] = progress
        self.emit({"type": "research_status", "id": job["id"], "text": text,
                   "fortschritt": round(max(0.0, min(progress, 1.0)), 3),
                   "quellen": len(job["quellen"]), "bloecke": len(job["bloecke"])})

    def _add_block(self, job: dict[str, Any], block: dict[str, Any]) -> None:
        block = dict(block)
        block["id"] = f"b{len(job['bloecke']) + 1}"
        job["bloecke"].append(block)
        self.emit({"type": "research_block", "id": job["id"], "block": block})

    def _add_sources(self, job: dict[str, Any], sources: list[dict[str, str]]) -> None:
        known = {s["url"] for s in job["quellen"]}
        job["quellen"].extend(s for s in sources if s["url"] not in known)

    @property
    def brain(self) -> Any | None:
        """ASTRA BRAIN für „erst im Brain, dann im Web“ (research.brain_zuerst)."""
        if not self.settings.get("brain_zuerst", True):
            return None
        if not self._brain_checked:
            self._brain_checked = True
            try:
                from .brain_view import create_brain_view
                self._brain = create_brain_view(self.config, self)
            except Exception as exc:  # noqa: BLE001 – ohne Brain geht es auch
                log.info("Brain für Recherchen nicht verfügbar: %s", exc)
        return self._brain

    def _brain_first(self, job: dict[str, Any]) -> str:
        """Zuerst im Brain suchen und die Treffer sofort als Karten zeigen.
        Gibt zurück, was schon bekannt ist (für die Websuche als Zusatzwissen)."""
        brain = self.brain
        if brain is None:
            return ""
        self._status(job, "Suche zuerst im ASTRA BRAIN", 0.04)
        try:
            limit = max(1, min(int(self.settings.get("brain_treffer", 6)), 20))
        except (TypeError, ValueError):
            limit = 6
        box: dict[str, Any] = {}
        worker = threading.Thread(target=lambda: box.update(brain.lookup(job["thema"], limit)), daemon=True)
        worker.start()
        worker.join(20)                 # Brain hängt? Dann eben nur das Web
        cards = box.get("cards") or []
        for card in cards:
            block = _block_with_lines(card)
            if block:
                self._add_block(job, block)
        job["_brain_treffer"] = len(cards)
        if cards:
            self._status(job, f"{len(cards)} Einträge im Brain gefunden – ergänze aus dem Web", 0.08)
        return str(box.get("context") or "")

    @staticmethod
    def _with_brain(prompt: str, context: str) -> str:
        if not context:
            return prompt
        return (prompt + "\n\nIm persönlichen Wissensnetz (ASTRA BRAIN) des Benutzers steht dazu schon:\n"
                + context[:4000] + "\nDiese Einträge werden bereits als eigene Karten angezeigt. Wiederhole sie "
                "NICHT, sondern ergänze sie mit neuen, aktuellen Informationen aus dem Web. Widerspricht das Web "
                "einem Brain-Eintrag, weise in einer Karte ausdrücklich darauf hin.")

    def _run(self, job: dict[str, Any]) -> None:
        log.info("Recherche gestartet: „%s“ (Modus %s, Modelle: %s)", job["thema"],
                 self.settings.get("modus", "spar"), ", ".join(self.models[:6]))
        self.emit({"type": "research_start", "id": job["id"], "thema": job["thema"], "titel": job["titel"]})
        try:
            self._status(job, "Starte Recherche-Agent", 0.02)
            job["_brain_kontext"] = self._brain_first(job)
            if str(self.settings.get("modus", "spar")).lower().startswith("spar"):
                self._run_spar(job)
                return
            plan = self._plan(job)
            job["titel"] = _clip(plan.get("titel") or job["titel"], 40).upper()
            self.emit({"type": "research_start", "id": job["id"], "thema": job["thema"], "titel": job["titel"]})

            questions = [q for q in plan.get("unterthemen", []) if isinstance(q, str) and q.strip()]
            questions = questions[: int(self.settings.get("unterthemen", 5))] or [job["thema"]]
            media_terms = self._media_jobs(plan)
            total = len(questions) + len(media_terms) + 1
            done = 0
            self._status(job, f"{len(questions)} Unterthemen geplant", 0.08)

            workers = max(1, int(self.settings.get("parallel", 2)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(self._search, job, q): q for q in questions}
                for fut in as_completed(futures):
                    if self._cancel.is_set():
                        break
                    question = futures[fut]
                    done += 1
                    try:
                        blocks, sources = fut.result()
                    except Exception as exc:  # ein Unterthema darf scheitern
                        log.exception("Recherche-Fehler")
                        self._status(job, f"Fehler bei: {_clip(question, 60)} ({exc})", 0.08 + 0.8 * done / total)
                        continue
                    self._add_sources(job, sources)
                    for block in blocks:
                        block["quellen"] = sources[:4]
                        self._add_block(job, block)
                    self._status(job, f"Ausgewertet: {_clip(question, 70)}", 0.08 + 0.8 * done / total)

            for kind, term in media_terms:
                if self._cancel.is_set():
                    break
                done += 1
                self._status(job, f"Suche {'Videos' if kind == 'video' else 'Bilder'}: {term}",
                             0.08 + 0.8 * done / total)
                try:
                    if kind == "video":
                        found = self._video_search(term, os.environ["YOUTUBE_API_KEY"], 1)
                    else:
                        found = self._image_search(term, 1)
                except Exception as exc:  # Medien sind nur Beiwerk
                    log.warning("Mediensuche fehlgeschlagen (%s): %s", term, exc)
                    continue
                for block in found:
                    self._add_block(job, block)

            if self._cancel.is_set():
                job["status"] = "abgebrochen"
                job["fazit"] = "Die Recherche wurde abgebrochen."
            else:
                self._status(job, "Erstelle Fazit", 0.95)
                try:
                    job["fazit"] = self._summary(job)
                except Exception as exc:  # noqa: BLE001 – die Karten sind ja schon da
                    log.warning("Fazit fehlgeschlagen: %s", exc)
                    job["fazit"] = "Die Recherche ist fertig – ein Fazit konnte ich gerade nicht schreiben."
                job["status"] = "fertig"
            self._save(job)
            self.emit({"type": "research_done", "id": job["id"], "fazit": job["fazit"],
                       "quellen": len(job["quellen"]), "bloecke": len(job["bloecke"]),
                       "status": job["status"]})
        except Exception as exc:
            log.exception("Recherche-Fehler")
            n = job.get("_brain_treffer", 0)
            if n and not self._cancel.is_set():
                # Die Brain-Karten sind schon da – dann ist das kein kompletter Fehlschlag
                grund = _friendly(exc, self.timeout).removeprefix("Recherche fehlgeschlagen: ")
                job["status"] = "fertig"
                job["fazit"] = (f"Im Brain habe ich {'einen Eintrag' if n == 1 else f'{n} Einträge'} zu "
                                f"{job['thema']} gefunden, die siehst du im Dashboard. Die Websuche hat gerade "
                                f"nicht geklappt: {_short(grund)}")
                self._save(job)
                self.emit({"type": "research_done", "id": job["id"], "fazit": job["fazit"],
                           "quellen": len(job["quellen"]), "bloecke": len(job["bloecke"]),
                           "status": job["status"]})
                return
            job["status"] = "fehler"
            self._save(job)
            text = _friendly(exc, self.timeout)
            log.error("Recherche „%s“ fehlgeschlagen: %s", job["thema"], text)
            self.emit({"type": "research_error", "id": job["id"], "text": text})

    def _max_blocks(self, anzahl: int) -> int:
        """Höchstzahl der Info-Karten: research.max_bloecke (mind. unterthemen, höchstens 40)."""
        try:
            wanted = int(self.settings.get("max_bloecke") or 0)
        except (TypeError, ValueError):
            wanted = 0
        return min(40, max(anzahl, wanted)) if wanted > 0 else anzahl + 4

    def _run_spar(self, job: dict[str, Any]) -> None:
        """Spar-Modus: EINE Gemini-Anfrage mit Google-Suche liefert Titel, alle
        Blöcke, Suchbegriffe für Medien und das Fazit. Schont das Gratis-Limit."""
        from google.genai import types

        anzahl = max(2, int(self.settings.get("unterthemen", 4)))
        self._status(job, "Recherchiere im Web – das dauert meist 1–3 Minuten", 0.1)
        job["_fortschritt"] = 0.1
        prompt = self._with_brain(SPAR_PROMPT.format(
            thema=job["thema"], heute=_now_text(), anzahl=anzahl, max_bloecke=self._max_blocks(anzahl),
            bilder=int(self.settings.get("bilder_anzahl", 3)),
            videos=int(self.settings.get("videos_anzahl", 2)),
        ), job.get("_brain_kontext", ""))

        def usable(response: Any) -> tuple[dict[str, Any], list[dict[str, str]]]:
            # Nur eine Antwort mit mindestens einer brauchbaren Karte zählt als Erfolg
            text = (getattr(response, "text", None) or "").strip()
            if not text:
                raise ValueError("leere Antwort")
            try:
                data = parse_json_text(text)
            except (json.JSONDecodeError, ValueError):
                data = None
            if not isinstance(data, dict):
                data = {"bloecke": [{"art": "text", "titel": job["thema"], "text": text}]}
            if not any(normalize_block(b) for b in (data.get("bloecke") or [])):
                raise ValueError("keine verwertbaren Ergebnisse")
            return data, _grounding_sources(response)

        try:
            data, sources = self._generate(
                job, accept=usable, contents=prompt,
                config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]),
            )
        except ResearchFailed as failed:
            if self._cancel.is_set() or not self.settings.get("ohne_websuche_notfalls", True):
                raise
            # Letzter Ausweg: ohne Google-Suche aus dem Wissen des Modells – lieber ein
            # Dashboard mit (evtl. nicht ganz aktuellen) Infos als gar keins.
            self._status(job, "Websuche klappt gerade nicht – recherchiere ohne Websuche", 0.3)
            try:
                data, sources = self._generate(
                    job, accept=usable,
                    contents=prompt + "\n\nHINWEIS: Die Google-Suche ist gerade nicht verfügbar. "
                                      "Antworte aus deinem eigenen Wissen und kennzeichne unsichere oder "
                                      "möglicherweise veraltete Angaben.",
                )
            except Exception:  # noqa: BLE001 – der ursprüngliche Fehler erklärt mehr
                raise failed from None
            data["fazit"] = ((data.get("fazit") or "").strip() + " Hinweis: ohne aktuelle Websuche "
                             "erstellt, die Angaben können veraltet sein.").strip()
        if data.get("titel"):
            job["titel"] = _clip(data["titel"], 40).upper()
            self.emit({"type": "research_start", "id": job["id"], "thema": job["thema"], "titel": job["titel"]})
        self._add_sources(job, sources)
        for raw in (data.get("bloecke") or [])[: self._max_blocks(anzahl)]:
            block = normalize_block(raw)
            if block:
                block["quellen"] = sources[:4]
                self._add_block(job, block)
        self._status(job, "Ergebnisse ausgewertet", 0.6)

        media_terms = self._media_jobs(data)
        for n, (kind, term) in enumerate(media_terms, 1):
            if self._cancel.is_set():
                break
            self._status(job, f"Suche {'Videos' if kind == 'video' else 'Bilder'}: {term}",
                         0.6 + 0.3 * n / max(1, len(media_terms)))
            try:
                if kind == "video":
                    found = self._video_search(term, os.environ["YOUTUBE_API_KEY"], 1)
                else:
                    found = self._image_search(term, 1)
            except Exception as exc:  # Medien sind nur Beiwerk
                print(f"[Recherche] Mediensuche fehlgeschlagen ({term}): {exc}")
                continue
            for block in found:
                self._add_block(job, block)

        if self._cancel.is_set():
            job["status"] = "abgebrochen"
            job["fazit"] = "Die Recherche wurde abgebrochen."
        else:
            fazit = data.get("fazit")
            job["fazit"] = (fazit.strip() if isinstance(fazit, str) and fazit.strip()
                            else "Die Recherche ist fertig.")
            job["status"] = "fertig"
        self._save(job)
        self.emit({"type": "research_done", "id": job["id"], "fazit": job["fazit"],
                   "quellen": len(job["quellen"]), "bloecke": len(job["bloecke"]),
                   "status": job["status"]})

    # --------------------------------------------------------- Einzelschritte
    def _media_jobs(self, plan: dict[str, Any]) -> list[tuple[str, str]]:
        jobs: list[tuple[str, str]] = []
        if self.settings.get("bilder", True):
            n = int(self.settings.get("bilder_anzahl", 3))
            jobs += [("bild", t) for t in plan.get("bildsuche", [])[:n] if isinstance(t, str) and t.strip()]
        if self.settings.get("videos", True) and os.environ.get("YOUTUBE_API_KEY"):
            n = int(self.settings.get("videos_anzahl", 2))
            jobs += [("video", t) for t in plan.get("videosuche", [])[:n] if isinstance(t, str) and t.strip()]
        return jobs

    def _plan(self, job: dict[str, Any]) -> dict[str, Any]:
        from google.genai import types

        prompt = self._with_brain(PLAN_PROMPT.format(
            thema=job["thema"], heute=_now_text(),
            anzahl=int(self.settings.get("unterthemen", 5)),
            bilder=int(self.settings.get("bilder_anzahl", 3)),
            videos=int(self.settings.get("videos_anzahl", 2)),
        ), job.get("_brain_kontext", ""))
        def usable(response: Any) -> dict[str, Any]:
            plan = parse_json_text(getattr(response, "text", None) or "")
            if not isinstance(plan, dict):
                raise ValueError("Der Rechercheplan hat ein unerwartetes Format.")
            return plan

        return self._generate(
            job, accept=usable, contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json", response_json_schema=PLAN_SCHEMA),
        )

    def _generate(self, job: dict[str, Any] | None = None, accept: Callable[[Any], Any] | None = None,
                  **kwargs: Any) -> Any:
        """Gemini-Anfrage, die nicht an einem einzelnen Modell scheitert: Geht bei einem
        Modell IRGENDETWAS schief (Limit, Überlastung, Zeitlimit, ungültige Anfrage, leere
        oder unbrauchbare Antwort), wird der Reihe nach das nächste Modell probiert.

        accept(response) prüft die Antwort und gibt das Ergebnis zurück; wirft es einen
        Fehler, gilt die Antwort als unbrauchbar. Ohne accept wird die Antwort zurückgegeben."""
        kwargs.pop("model", None)
        from .brain_gemini import friendly_error, generate_with_retry, mark_unusable, should_switch_model

        models = self.models
        if not models:
            raise RuntimeError("Kein Gemini-Modell verfügbar.")
        errors_seen: list[str] = []
        last: BaseException | None = None
        budget = self._budget_seconds()
        for i, model in enumerate(models):
            if self._cancel.is_set():
                raise RuntimeError("Die Recherche wurde abgebrochen.")
            if last is not None and job is not None and time.time() - job.get("start", time.time()) > budget:
                errors_seen.append(f"nach {round(budget / 60)} Minuten aufgegeben")
                break
            is_last = i + 1 >= len(models)
            try:
                response = generate_with_retry(self.client, wait=is_last, model=model, **kwargs)
                return accept(response) if accept else response
            except Exception as exc:  # noqa: BLE001 – jedes Problem -> nächstes Modell
                last = exc
                reason = _short(friendly_error(exc) if not isinstance(exc, ValueError) else str(exc))
                errors_seen.append(f"{model}: {reason}")
                log.warning("Recherche mit %s fehlgeschlagen: %s", model, exc)
                print(f"[Recherche] {model} fehlgeschlagen: {reason}")
                if should_switch_model(exc):
                    mark_unusable(model, exc)   # Limits/Überlastung merken (wie im Chat)
                if job is not None and not is_last:
                    self._status(job, f"{model} hat nicht geklappt – versuche {models[i + 1]}",
                                 job.get("_fortschritt", 0.1))
        assert last is not None
        raise ResearchFailed(last, errors_seen)

    def _search(self, job: dict[str, Any], question: str) -> tuple[list[dict], list[dict]]:
        from google.genai import types

        response = self._generate(
            job,
            contents=SEARCH_PROMPT.format(frage=question, thema=job["thema"], heute=_now_text()),
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]),
        )
        sources = _grounding_sources(response)
        text = response.text or ""
        try:
            data = parse_json_text(text)
            raw_blocks = data.get("bloecke", []) if isinstance(data, dict) else []
        except (json.JSONDecodeError, ValueError):
            # Modell hat kein JSON geliefert -> Antwort als einfache Textkarte zeigen
            raw_blocks = [{"art": "text", "titel": question, "text": text}]
        blocks = [b for b in (normalize_block(r) for r in raw_blocks[:3]) if b]
        return blocks, sources

    def _summary(self, job: dict[str, Any]) -> str:
        lines = []
        for b in job["bloecke"]:
            if b["art"] in ("text", "zahl", "diagramm"):
                extra = f" ({b.get('wert')})" if b.get("wert") else ""
                lines.append(f"- {b['titel']}{extra}: {b['text']}")
        if not lines:
            return "Ich habe dazu leider keine verwertbaren Ergebnisse gefunden."
        response = self._generate(
            job,
            contents=SUMMARY_PROMPT.format(thema=job["thema"], inhalt="\n".join(lines)[:12000]),
        )
        return (response.text or "").strip() or "Die Recherche ist fertig."


class ResearchFailed(RuntimeError):
    """Kein Modell hat eine brauchbare Antwort geliefert."""

    def __init__(self, last: BaseException, attempts: list[str]) -> None:
        super().__init__("; ".join(attempts) or str(last))
        self.last = last
        self.attempts = attempts


def _short(text: str, limit: int = 160) -> str:
    """Erster Satz einer Meldung, gekürzt."""
    first = re.split(r"(?<=[.!?])\s", str(text).strip(), maxsplit=1)[0]
    return first if len(first) <= limit else first[: limit - 1] + "…"


def _friendly(exc: BaseException, seconds: float = 0) -> str:
    if isinstance(exc, ResearchFailed):
        tried = [a for a in exc.attempts if ":" in a]
        main = _friendly(exc.last, seconds).removeprefix("Recherche fehlgeschlagen: ")
        if len(tried) <= 1:
            return "Recherche fehlgeschlagen: " + main
        return (f"Recherche fehlgeschlagen: Keines der {len(tried)} Modelle hat geklappt. "
                f"Zuletzt: {main} Versucht: " + " | ".join(exc.attempts))
    try:
        from .brain_gemini import TIMEOUT_TEXT, friendly_error
        text = friendly_error(exc)
        if text == TIMEOUT_TEXT:
            dauer = f" (über {round(seconds / 60)} Minuten)" if seconds >= 60 else ""
            return (f"Recherche fehlgeschlagen: Gemini hat zu lange gebraucht{dauer}. Versuch es "
                    "noch einmal oder stell research.timeout_sekunden in config.yaml höher.")
        return "Recherche fehlgeschlagen: " + text
    except Exception:  # pragma: no cover
        return f"Recherche fehlgeschlagen: {exc}"


def text_emitter(notify: Callable[[str], None]) -> Emit:
    """Für Terminal-/Sprachmodus: nur Fertig- und Fehlermeldungen ausgeben."""

    def emit(payload: dict[str, Any]) -> None:
        if payload.get("type") == "research_done":
            notify(f"Recherche fertig ({payload.get('bloecke')} Blöcke, {payload.get('quellen')} Quellen). "
                   f"{payload.get('fazit', '')}")
        elif payload.get("type") == "research_error":
            notify(payload.get("text", "Recherche fehlgeschlagen."))

    return emit
