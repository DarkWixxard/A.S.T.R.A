"""Brain-Ansicht: Treffer aus ASTRA BRAIN direkt im Recherche-Dashboard des HUD zeigen.

Ganz ohne KI-Modell: Die Daten liegen schon im Brain, ASTRA holt sie nur ab, ordnet sie
in Kacheln (Eintrag, Art, Inhalt, Verknüpfungen) und baut daraus eine kurze, vorlesbare
Zusammenfassung. Das dauert typischerweise unter einer Sekunde und kostet keine
Gemini-Anfrage.

Zwei Wege führen hierher:
  * Schnellweg: Erkennt ``match_query`` eine Brain-Frage („Was weiß ich über X?“,
    „Such im Brain nach X“), beantwortet das HUD sie direkt – Gemini wird gar nicht gefragt.
  * Über das Werkzeug ``brain_search``: Sucht das Modell selbst im Brain, öffnet sich
    das Dashboard zusätzlich (ohne eigene Sprachausgabe, die Antwort kommt vom Modell).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .config import Config

log = logging.getLogger("astra.brain_view")

# Deutsche Namen für die Eintragsarten des Brain
TYPE_LABELS = {
    "knowledge": "Wissen", "project": "Projekt", "idea": "Idee", "memory": "Erinnerung",
    "note": "Notiz", "experience": "Erfahrung", "rule": "Regel", "function": "Funktion",
    "person": "Person", "task": "Aufgabe", "source": "Quelle", "concept": "Begriff",
}
UNCONFIRMED = {"hypothesis", "ai_suggestion"}

# Sätze, die ohne KI direkt ins Brain gehen. Bewusst eng gefasst: "Was weißt DU über
# Napoleon?" ist eine Wissensfrage an ASTRA und bleibt beim Sprachmodell.
_LEAD = r"^(?:hey\s+)?(?:astra[\s,]+)?(?:kannst du\s+(?:mir\s+)?|bitte\s+|mal\s+)*"
_PATTERNS = [
    # „Such (mal) im Brain nach X“, „Durchsuch mein Brain nach X“, „Schau im Brain nach X“
    _LEAD + r"(?:such|durchsuch|schau|guck)\w*\s+(?:mal\s+)?(?:bitte\s+)?(?:im|in meinem|in deinem|mein|das|dein)\s+brain\s+"
             r"(?:mal\s+)?(?:nach|zu|über|für)?\s*(?P<q>.+?)(?:\s+nach)?$",
    # „Was weiß ich über X“, „Was steht im Brain über/zu X“, „Was hab ich im Brain zu X“
    _LEAD + r"was\s+(?:weiß|weiss)\s+ich\s+(?:alles\s+)?(?:über|zu|von)\s+(?P<q>.+)$",
    _LEAD + r"was\s+(?:steht|gibt es|hab ich|habe ich|haben wir)\s+(?:alles\s+)?(?:im|in meinem)\s+brain\s+"
             r"(?:über|zu|von|zum|zur)\s+(?P<q>.+)$",
    # „Zeig (mir) (aus dem / im) Brain X“, „Hol (mir) X aus dem Brain (raus)“
    _LEAD + r"(?:zeig|öffne|hol)\w*\s+(?:mir\s+)?(?:alles\s+)?(?:aus dem|im|aus meinem|in meinem)\s+brain\s+"
             r"(?:über|zu|von|zum|zur)?\s*(?P<q>.+)$",
    _LEAD + r"(?:zeig|hol|such)\w*\s+(?:mir\s+)?(?:alles\s+)?(?:über|zu)?\s*(?P<q>.+?)\s+(?:aus dem|aus meinem|im)\s+brain(?:\s+raus)?$",
    # „Brain: X“
    r"^brain\s*[:,]\s*(?P<q>.+)$",
]
_COMPILED = [re.compile(p, re.IGNORECASE) for p in _PATTERNS]


def match_query(text: str) -> str | None:
    """Liefert den Suchbegriff, wenn der Satz eine reine Brain-Abfrage ist, sonst None."""
    text = re.sub(r"\s+", " ", (text or "").strip()).rstrip(" ?!.")
    if not text or "brain" not in text.lower() and not re.search(r"was\s+wei(ß|ss)\s+ich", text, re.I):
        return None
    for pattern in _COMPILED:
        m = pattern.match(text)
        if m:
            q = m.group("q").strip(" ,.;:?!\"'„“")
            q = re.sub(r"^(?:alles\s+)?(?:über|zu|zum|zur|von)\s+", "", q, flags=re.I)
            q = re.sub(r"^(?:dem|den|der|die|das|mein(?:em|en|er)?)\s+(?=\S)", "", q, flags=re.I)
            q = re.sub(r"\s+(?:raus|heraus)$", "", q, flags=re.I)
            if 1 < len(q) <= 200:
                return q
    return None


def _first_sentences(text: str, limit: int = 220) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[: end + 1] if end > 60 else cut.rsplit(" ", 1)[0] + " …").strip()


def _excerpt(text: str, limit: int = 700) -> str:
    """Inhalt eines Eintrags fürs Dashboard: Zeilen und Listen bleiben erhalten,
    Markdown-Zeichen (#, **, `) fallen weg. Lange Texte werden sauber gekürzt."""
    lines = []
    for raw in str(text or "").splitlines():
        line = re.sub(r"^\s{0,3}#{1,6}\s*", "", raw)          # Überschriften
        line = re.sub(r"(\*\*|__|`)", "", line)                # fett, Code
        line = re.sub(r"^\s*[-*+]\s+", "• ", line)              # Aufzählungen
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            lines.append(line)
    out, used = [], 0
    for line in lines:
        if used + len(line) > limit:
            rest = limit - used
            if rest > 80:
                out.append(_first_sentences(line, rest))
            elif out:
                out[-1] += " …"
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def _type_label(node: dict[str, Any]) -> str:
    kind = str(node.get("type") or "").lower()
    return TYPE_LABELS.get(kind, kind.capitalize() or "Eintrag")


class BrainView:
    """Baut aus Brain-Treffern ein Dashboard im Recherche-HUD."""

    def __init__(self, config: Config, research: Any, client: Any) -> None:
        self.config = config
        self.research = research      # ResearchManager (liefert emit, Speicherort, Verlauf)
        self.client = client          # integrations.brain.BrainClient
        self._last: tuple[str, float] = ("", 0.0)
        self._lock = threading.Lock()

    @property
    def settings(self) -> dict[str, Any]:
        return self.config.section("brain")

    @property
    def fast_path(self) -> bool:
        return bool(self.settings.get("schnellsuche", True))

    def match(self, text: str) -> str | None:
        return match_query(text) if self.fast_path else None

    # ---------------------------------------------------------------- Ablauf
    def show(self, query: str, speak: bool = True) -> dict[str, Any]:
        """Sucht im Brain, füllt das Dashboard und liefert {"fazit", "treffer"}.

        speak=False: Das Dashboard zeigt kein Fazit an und liest nichts vor (wenn die
        Antwort ohnehin vom Sprachmodell kommt)."""
        query = query.strip()
        with self._lock:  # gleiche Suche kurz hintereinander (Modell ruft oft doppelt) nur einmal
            last_q, last_t = self._last
            if not speak and last_q == query.lower() and time.time() - last_t < 20:
                return {"fazit": "", "treffer": -1}
            self._last = (query.lower(), time.time())

        limit = max(1, min(int(self.settings.get("ansicht_treffer", 30)), 100))
        job = self.research.open_view(query, titel=f"BRAIN: {query}".upper(), art="brain")
        self.research.view_status(job, "Durchsuche das Brain", 0.15)
        try:
            try:
                res = self.client.search(query, limit)
            except Exception:  # noqa: BLE001 – manche Brain-Versionen erlauben nur kleinere Limits
                if limit <= 20:
                    raise
                log.info("Brain-Suche mit limit=%s abgelehnt – versuche 20", limit)
                res = self.client.search(query, 20)
        except Exception as exc:  # noqa: BLE001 – Fehlermeldung ist schon verständlich
            self.research.view_error(job, f"Brain-Suche fehlgeschlagen: {exc}")
            return {"fazit": f"Das Brain konnte ich gerade nicht durchsuchen: {exc}", "treffer": 0}

        items = res.get("items", []) if isinstance(res, dict) else (res or [])
        hits = []
        for item in items:
            node = item.get("node", item) if isinstance(item, dict) else None
            if isinstance(node, dict) and node.get("id"):
                hits.append((node, item.get("graph_reason") if isinstance(item, dict) else None))
        if not hits:
            fazit = f"Im Brain habe ich zu {query} nichts gefunden."
            self.research.view_block(job, {"art": "text", "label": "BRAIN", "titel": "Keine Treffer",
                                           "text": f"Zu „{query}“ gibt es im Brain noch keinen Eintrag."})
            self.research.view_done(job, fazit if speak else "")
            return {"fazit": fazit, "treffer": 0}

        self.research.view_status(job, f"{len(hits)} Treffer – lese Einträge", 0.4)
        # Einträge parallel lesen (lokaler Server, das geht schnell)
        with ThreadPoolExecutor(max_workers=min(6, len(hits))) as pool:
            details = list(pool.map(lambda h: self._details(h[0]), hits))

        # Überblick: Anzahl und Verteilung der Arten
        kinds: dict[str, int] = {}
        for node, _ in hits:
            kinds[_type_label(node)] = kinds.get(_type_label(node), 0) + 1
        self.research.view_block(job, {"art": "zahl", "label": "BRAIN", "titel": "Treffer im Brain",
                                       "wert": str(len(hits)),
                                       "text": ", ".join(f"{n}× {k}" for k, n in kinds.items())})
        if len(kinds) >= 2 and max(kinds.values()) >= 2:   # nur, wenn das Diagramm etwas zeigt
            self.research.view_block(job, {"art": "diagramm", "label": "ÜBERBLICK",
                                           "titel": "Arten der Einträge", "labels": list(kinds),
                                           "werte": list(kinds.values()), "einheit": "Einträge"})

        for block in self._cards(hits, details):
            self.research.view_block(job, block)

        fazit = self._summary(query, hits, details)
        self.research.view_done(job, fazit if speak else "")
        return {"fazit": fazit, "treffer": len(hits)}

    def _search(self, query: str, limit: int) -> list[tuple[dict[str, Any], Any]]:
        try:
            res = self.client.search(query, limit)
        except Exception:  # noqa: BLE001 – manche Brain-Versionen erlauben nur kleinere Limits
            if limit <= 20:
                raise
            res = self.client.search(query, 20)
        items = res.get("items", []) if isinstance(res, dict) else (res or [])
        hits = []
        for item in items:
            node = item.get("node", item) if isinstance(item, dict) else None
            if isinstance(node, dict) and node.get("id"):
                hits.append((node, item.get("graph_reason") if isinstance(item, dict) else None))
        return hits

    def _cards(self, hits: list, details: list, prefix: str = "") -> list[dict[str, Any]]:
        """Eine Textkarte pro Brain-Eintrag (mit Verknüpfungen und Bestätigungs-Hinweis)."""
        cards = []
        for (node, reason), (full, links) in zip(hits, details):
            node = {**node, **(full or {})}
            text = _excerpt(node.get("content") or node.get("description") or "", 700)
            name = str(node.get("name") or "").strip().lower()
            if name and text.split("\n", 1)[0].strip().lower() == name:   # Überschrift = Titel
                text = text.split("\n", 1)[1] if "\n" in text else ""
            extra = []
            if links:
                extra.append("Verknüpft mit: " + ", ".join(links[:6]) + (" …" if len(links) > 6 else ""))
            if reason and not any(name in str(reason) for name in links):
                extra.append(f"Gefunden über: {_first_sentences(reason, 120)}")
            if str(node.get("epistemic_status") or "") in UNCONFIRMED:
                extra.append("(noch nicht von dir bestätigt)")
            kind = _type_label(node)
            tags = [str(t) for t in node.get("tags") or [] if str(t).lower() != kind.lower()]
            label = prefix + kind + (f" · {', '.join(tags[:2])}" if tags else "")
            raw_text = node.get("content") or node.get("description") or ""
            full = _excerpt(raw_text, 8000)
            if name and full.split("\n", 1)[0].strip().lower() == name:
                full = full.split("\n", 1)[1] if "\n" in full else ""
            card = {"art": "text", "label": label, "titel": node.get("name") or "Eintrag",
                    "text": "\n".join([t for t in [text, *extra] if t])}
            if len(full) > len(text) + 20:          # vergrößert: ganzer Eintrag
                card["volltext"] = "\n".join([t for t in [full, *extra] if t])
            cards.append(card)
        return cards

    def lookup(self, query: str, limit: int = 6) -> dict[str, Any]:
        """Für den Recherche-Agenten: Brain-Karten plus kurzer Text, was schon bekannt ist.
        Zeigt selbst nichts an. Fehler -> leeres Ergebnis (die Websuche läuft trotzdem)."""
        empty = {"cards": [], "context": "", "count": 0}
        try:
            hits = self._search(query.strip(), max(1, min(limit, 20)))[:limit]
        except Exception as exc:  # noqa: BLE001
            log.info("Brain-Suche für Recherche fehlgeschlagen: %s", exc)
            return empty
        if not hits:
            return empty
        with ThreadPoolExecutor(max_workers=min(6, len(hits))) as pool:
            details = list(pool.map(lambda h: self._details(h[0]), hits))
        context = []
        for (node, _), (full, _) in zip(hits, details):
            node = {**node, **(full or {})}
            lead = _first_sentences(node.get("description") or node.get("content") or "", 300)
            context.append(f"- {node.get('name', 'Eintrag')}: {lead}")
        return {"cards": self._cards(hits, details, prefix="BRAIN · "), "context": "\n".join(context),
                "count": len(hits)}

    def _details(self, node: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """Volltext und Namen der verknüpften Einträge (Fehler -> nur Suchtreffer zeigen)."""
        full = None
        try:
            full = self.client.node(node["id"])
        except Exception as exc:  # noqa: BLE001
            log.info("Brain-Eintrag %s nicht lesbar: %s", node.get("id"), exc)
        links: list[str] = []
        try:
            graph = self.client.subgraph(node["id"], 1) or {}
            names = {n.get("id"): n.get("name") for n in graph.get("nodes", []) if isinstance(n, dict)}
            for edge in graph.get("edges") or []:
                src = edge.get("source", edge.get("source_id"))
                other = edge.get("target", edge.get("target_id")) if src == node["id"] else src
                name = names.get(other)
                if name and name not in links and other != node["id"]:
                    links.append(str(name))
        except Exception:  # noqa: BLE001 – Verknüpfungen sind nur Beiwerk
            pass
        return full, links

    @staticmethod
    def _summary(query: str, hits: list, details: list) -> str:
        """Kurze, vorlesbare Zusammenfassung – nur aus den Daten, ohne Sprachmodell."""
        n = len(hits)
        top, _ = hits[0]
        top = {**top, **(details[0][0] or {})}
        lead = _first_sentences(top.get("description") or top.get("content") or "", 200)
        words = "einen Eintrag" if n == 1 else f"{n} Einträge"
        out = f"Im Brain habe ich {words} zu {query} gefunden. "
        out += f"Am passendsten ist „{top.get('name', 'ein Eintrag')}“ ({_type_label(top)})"
        out += f": {lead}" if lead else "."
        if not out.endswith((".", "!", "?", "…")):
            out += "."
        others = [h[0].get("name") for h in hits[1:4] if h[0].get("name")]
        if others:
            out += " Außerdem: " + ", ".join(f"„{o}“" for o in others) + "."
        out += " Alles Weitere siehst du im Dashboard."
        return out


def create_brain_view(config: Config, research: Any) -> BrainView | None:
    """BrainView, wenn ASTRA BRAIN eingerichtet ist und ein Dashboard da ist."""
    if research is None:
        return None
    from .integrations.brain import client_from_config

    client = client_from_config(config)
    return BrainView(config, research, client) if client else None
