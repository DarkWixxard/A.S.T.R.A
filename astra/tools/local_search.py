"""Websuche für den lokalen Modus – es gehen **nur die Suchbegriffe** hinaus.

Reihenfolge:
  1. eigene SearXNG-Instanz (``search.searxng_url``, z. B. auf dem Raspberry Pi) –
     die privateste Variante, liefert JSON,
  2. sonst DuckDuckGo (HTML-Ergebnisseite, kein Schlüssel nötig).

Gedächtnis, Dateien oder der Gesprächsverlauf werden nie mitgeschickt. Ergebnisse sind
als nicht vertrauenswürdig markiert; für ganze Seiten gibt es ``fetch_url``.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from html import unescape
from typing import Any, Callable

from ..config import Config
from .registry import ToolRegistry
from .web_fetch import UNTRUSTED_NOTE, USER_AGENT

MAX_RESULTS = 6

Fetch = Callable[[str], str]


def _get(url: str, timeout: float = 10) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "de,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(2_000_000).decode("utf-8", errors="replace")


def _strip_tags(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", html))).strip()


def parse_duckduckgo(html: str) -> list[dict[str, str]]:
    results = []
    for block in re.findall(r'<div class="result[ "].*?(?=<div class="result[ "]|$)', html, re.S):
        link = re.search(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        href = unescape(link.group(1))
        target = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query).get("uddg", [href])[0]
        if "duckduckgo.com/y.js" in target:  # Werbung
            continue
        snippet = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        results.append({"titel": _strip_tags(link.group(2)), "url": target,
                        "auszug": _strip_tags(snippet.group(1)) if snippet else ""})
        if len(results) >= MAX_RESULTS:
            break
    return results


def search(query: str, searxng_url: str = "", fetch: Fetch | None = None, language: str = "de") -> dict[str, Any]:
    fetch = fetch or _get
    if searxng_url:
        url = searxng_url.rstrip("/") + "/search?" + urllib.parse.urlencode(
            {"q": query, "format": "json", "language": language})
        data = json.loads(fetch(url))
        results = [{"titel": r.get("title", ""), "url": r.get("url", ""), "auszug": r.get("content", "")}
                   for r in data.get("results", [])[:MAX_RESULTS]]
        source = "SearXNG"
    else:
        html = fetch("https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query, "kl": "de-de"}))
        results = parse_duckduckgo(html)
        source = "DuckDuckGo"
    return {"hinweis": UNTRUSTED_NOTE, "quelle": source, "ergebnisse": results or "(keine Treffer)"}


def register_local_search(registry: ToolRegistry, config: Config) -> None:
    searxng = str(config.section("search").get("searxng_url") or "")
    language = config.assistant.get("language", "de")

    @registry.tool(
        "web_search",
        "Sucht im Internet nach aktuellen Informationen (Nachrichten, Preise, Öffnungszeiten, "
        "Ereignisse). Liefert Titel, Link und Auszug; für Details danach fetch_url benutzen. "
        "Nur allgemeine Suchbegriffe verwenden – niemals private Daten des Benutzers.",
        properties={"query": {"type": "string", "description": "Suchanfrage"}},
        required=["query"],
        status="sucht im Web",
    )
    def web_search(query: str) -> dict:
        return search(query, searxng, language=language)
