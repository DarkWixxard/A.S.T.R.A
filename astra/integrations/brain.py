"""Anbindung an ASTRA BRAIN (Wissensnetz, eigenes Repo „A.S.T.R.A-Brain“) – nur Standardbibliothek.

- Adresse in ``config.yaml`` (``brain.url``), der API-Schlüssel (``ab_…``) nur in der
  ``.env`` als ``ASTRA_BRAIN_KEY``. Der Schlüssel steht nur im Authorization-Header und
  taucht in keiner Fehlermeldung und keinem Log auf.
- Ohne HTTPS nur zu Adressen auf diesem Rechner bzw. im Heimnetz (Brain lauscht
  standardmäßig auf 127.0.0.1). Im Nur-lokal-Modus muss das Brain im Heimnetz liegen.
- ASTRA schreibt nie „verified“: Neues Wissen ist „hypothesis“ bzw. „ai_suggestion“,
  der Benutzer bestätigt es im Brain selbst.
"""

from __future__ import annotations

import json
import logging
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Callable

from ..config import Config
from ..privacy import is_private_url, local_only
from ..tools.registry import ToolRegistry

log = logging.getLogger("astra.brain_link")

KEY_ENV = "ASTRA_BRAIN_KEY"
API_PREFIX = "/api/v1"
MAX_TEXT = 1500  # Zeichen pro Feld in Werkzeug-Antworten (Kontext sparen)


class BrainError(RuntimeError):
    """Verständlicher Fehler ohne Zugangsdaten."""


class BrainDuplicate(BrainError):
    def __init__(self, message: str, candidates: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.candidates = candidates


class BrainClient:
    def __init__(self, url: str, key: str, ca_file: str = "", timeout: float = 15) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise BrainError("brain.url ist keine gültige Adresse (z. B. http://127.0.0.1:8000).")
        if parts.scheme == "http" and not is_private_url(url):
            raise BrainError("Das Brain außerhalb des Heimnetzes nur über HTTPS ansprechen "
                             "(brain.url mit https:// angeben).")
        self.base = url.rstrip("/")
        if self.base.endswith(API_PREFIX):
            self.base = self.base[: -len(API_PREFIX)]
        self._auth = f"Bearer {key}"
        self.timeout = timeout
        self._ctx = ssl.create_default_context(cafile=ca_file or None) if parts.scheme == "https" else None

    # ------------------------------------------------------------------ HTTP
    def request(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                body: Any = None) -> tuple[int, Any]:
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None}, doseq=True)
        url = f"{self.base}{API_PREFIX}{path}" + (f"?{query}" if query else "")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", self._auth)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as exc:
            raise self._friendly(exc) from None
        except ssl.SSLError as exc:
            raise BrainError(f"Zertifikat des Brain wird nicht vertraut ({exc.reason}) – "
                             "brain.ca_file prüfen.") from None
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise BrainError(f"ASTRA BRAIN ist nicht erreichbar ({reason}). Läuft der Brain-Server "
                             f"(start.bat bzw. ./start.sh) und stimmt brain.url?") from None
        except json.JSONDecodeError:
            raise BrainError("Das Brain hat keine gültige Antwort geschickt.") from None

    @staticmethod
    def _friendly(exc: urllib.error.HTTPError) -> BrainError:
        try:
            payload = json.loads(exc.read() or b"{}")
        except (ValueError, OSError):
            payload = {}
        detail = payload.get("detail") if isinstance(payload, dict) else None
        if isinstance(detail, dict):  # z. B. possible_duplicate
            payload, detail = {**payload, **detail}, detail.get("detail") or detail.get("message")
        detail = str(detail or "")[:300]
        code = exc.code
        if code == 401:
            return BrainError("Das Brain lehnt den Schlüssel ab – ASTRA_BRAIN_KEY in der .env prüfen.")
        if code == 403:
            return BrainError("Keine Berechtigung im Brain (Schlüssel-Rechte prüfen). " + detail)
        if code == 404:
            return BrainError("Im Brain nicht gefunden.")
        if code == 409:
            cands = payload.get("candidates") if isinstance(payload, dict) else None
            return BrainDuplicate("Ähnlicher Eintrag existiert schon.", list(cands or []))
        if code == 429:
            wait = payload.get("retry_after") if isinstance(payload, dict) else None
            return BrainError(f"Das Brain bremst gerade (zu viele Anfragen)"
                              + (f" – in {wait} s erneut versuchen." if wait else "."))
        if code == 422:
            return BrainError("Das Brain hat die Eingabe abgelehnt. " + detail)
        return BrainError(f"Das Brain meldet Fehler {code}. " + detail)

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params)[1]

    def post(self, path: str, body: Any, **params: Any) -> tuple[int, Any]:
        return self.request("POST", path, params=params, body=body)

    # ----------------------------------------------------------- Funktionen
    def me(self) -> dict[str, Any]:
        return self.get("/auth/me")

    def search(self, query: str, limit: int = 8, types: list[str] | None = None) -> Any:
        body = {"query": query, "limit": limit, "expand_graph": True}
        if types:
            body["types"] = types
        return self.post("/search/hybrid", body)[1]

    def node(self, node_id: str) -> dict[str, Any]:
        return self.get(f"/nodes/{_id(node_id)}")

    def subgraph(self, node_id: str, depth: int = 1) -> dict[str, Any]:
        return self.get(f"/graph/{_id(node_id)}", depth=depth)

    def create_node(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/nodes", body, duplicates="reject")[1]

    def update_node(self, node_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        return self.request("PATCH", f"/nodes/{_id(node_id)}", body=changes)[1]

    def link(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.post("/relationships", body)[1]

    def functions(self) -> Any:
        return self.get("/functions")

    def execute(self, function_id: str, data: dict[str, Any]) -> tuple[int, Any]:
        return self.post(f"/functions/{_id(function_id)}/execute", {"input": data})

    def execution(self, execution_id: str) -> Any:
        return self.get(f"/executions/{_id(execution_id)}")


def _id(value: str) -> str:
    value = str(value).strip()
    if not value or "/" in value or "?" in value or "#" in value:
        raise BrainError("Ungültige Brain-ID.")
    return urllib.parse.quote(value, safe="-_.")


def _cut(text: Any, limit: int = MAX_TEXT) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + " …"


def _short_node(node: dict[str, Any]) -> dict[str, Any]:
    out = {k: node.get(k) for k in ("id", "name", "type", "epistemic_status", "tags") if node.get(k)}
    if node.get("description"):
        out["beschreibung"] = _cut(node["description"], 300)
    return out


def client_from_config(config: Config) -> BrainClient | None:
    sec = config.section("brain")
    if not sec.get("enabled", False):
        return None
    url = str(sec.get("url") or "").strip()
    key = os.environ.get(KEY_ENV, "").strip()
    if not url:
        return None
    if not key:
        log.warning("ASTRA BRAIN deaktiviert: %s fehlt in der .env.", KEY_ENV)
        return None
    if local_only(config) and not is_private_url(url):
        log.warning("ASTRA BRAIN deaktiviert: Nur-lokal-Modus, aber brain.url liegt nicht im Heimnetz.")
        return None
    ca = str(config.resolve_path(sec["ca_file"])) if sec.get("ca_file") else ""
    try:
        return BrainClient(url, key, ca_file=ca, timeout=float(sec.get("timeout", 15)))
    except BrainError as exc:
        log.warning("ASTRA BRAIN deaktiviert: %s", exc)
        return None


def register_brain_tools(registry: ToolRegistry, config: Config, client: BrainClient | None = None,
                         on_search: Callable[[str], None] | None = None) -> bool:
    """Meldet die Brain-Werkzeuge an. False, wenn das Brain nicht eingerichtet ist.

    on_search(query): wird nach jeder erfolgreichen Suche aufgerufen (z. B. um die Treffer
    im Recherche-Dashboard des HUD zu zeigen)."""
    if client is None:
        client = client_from_config(config)
    if client is None:
        return False
    sec = config.section("brain")
    allow_execute = bool(sec.get("functions", False))

    def safe(func: Callable[[], Any]) -> Any:
        try:
            return func()
        except BrainError as exc:
            return {"fehler": str(exc)}

    @registry.tool(
        "brain_search",
        "Durchsucht ASTRA BRAIN, das Wissensnetz des Benutzers (Wissen, Projekte, Ideen, Notizen "
        "mit Verknüpfungen), nach Bedeutung und Stichworten.",
        properties={
            "query": {"type": "string", "description": "Wonach gesucht wird"},
            "limit": {"type": "integer", "description": "Maximale Treffer (Standard 8)"},
        },
        required=["query"],
        status="durchsucht das Brain",
        taints=True,
    )
    def brain_search(query: str, limit: int = 8) -> Any:
        def run() -> Any:
            res = client.search(query.strip(), max(1, min(int(limit or 8), 20)))
            items = res.get("items", []) if isinstance(res, dict) else (res or [])
            out = []
            for item in items:
                node = item.get("node", item) if isinstance(item, dict) else {}
                entry = _short_node(node)
                if isinstance(item, dict) and item.get("graph_reason"):
                    entry["warum"] = _cut(item["graph_reason"], 200)
                out.append(entry)
            if out and on_search is not None:
                try:
                    on_search(query.strip())
                except Exception:  # noqa: BLE001 – die Anzeige darf die Suche nie stören
                    log.exception("Brain-Dashboard konnte nicht geöffnet werden")
            return out or ["(keine Treffer im Brain)"]
        return safe(run)

    @registry.tool(
        "brain_read",
        "Liest einen Eintrag aus ASTRA BRAIN mit Inhalt und direkt verknüpften Einträgen.",
        properties={"node_id": {"type": "string", "description": "ID des Eintrags (aus brain_search)"}},
        required=["node_id"],
        status="liest im Brain",
        taints=True,
    )
    def brain_read(node_id: str) -> Any:
        def run() -> Any:
            node = client.node(node_id)
            out = _short_node(node)
            for key in ("content", "source"):
                if node.get(key):
                    out[key] = _cut(node[key])
            try:
                graph = client.subgraph(node_id, 1)
            except BrainError:
                graph = {}
            names = {n.get("id"): n.get("name") for n in graph.get("nodes", []) if isinstance(n, dict)}
            links = []
            for edge in graph.get("edges") or []:
                src = edge.get("source", edge.get("source_id"))
                other = edge.get("target", edge.get("target_id")) if src == node.get("id") else src
                links.append({"typ": edge.get("type"), "mit": names.get(other, other), "id": other})
            if links:
                out["verknuepfungen"] = links[:25]
            return out
        return safe(run)

    @registry.tool(
        "brain_remember",
        "Legt neues Wissen in ASTRA BRAIN an (als Vermutung, der Benutzer bestätigt es im Brain). "
        "Nur auf Wunsch des Benutzers, z. B. „merk dir das im Brain“. Existiert schon ein ähnlicher "
        "Eintrag, kommen die Kandidaten zurück – dann lieber den vorhandenen ergänzen (update_id).",
        properties={
            "name": {"type": "string", "description": "Kurzer, eindeutiger Titel"},
            "content": {"type": "string", "description": "Inhalt in ganzen Sätzen"},
            "type": {"type": "string", "enum": ["memory", "idea", "experience"],
                     "description": "Art des Eintrags (Standard memory)"},
            "tags": {"type": "array", "items": {"type": "string"}, "description": "Schlagwörter"},
            "related_ids": {"type": "array", "items": {"type": "string"},
                            "description": "IDs verwandter Einträge (werden verknüpft)"},
            "update_id": {"type": "string",
                          "description": "Statt neu anlegen: diesen vorhandenen Eintrag ergänzen"},
        },
        required=["name", "content"],
        status="speichert im Brain",
        preview=lambda a: {"vorschau": f"Im Brain speichern: „{a.get('name', '')}“"},
    )
    def brain_remember(name: str, content: str, type: str = "memory", tags: list | None = None,
                       related_ids: list | None = None, update_id: str = "") -> Any:
        source = "ASTRA-Gespräch " + datetime.now().strftime("%d.%m.%Y")

        def run() -> Any:
            if update_id:
                old = client.node(update_id)
                merged = (str(old.get("content") or "").rstrip() + "\n\n" + content.strip()).strip()
                node = client.update_node(update_id, {"content": merged,
                                                      "tags": sorted(set(old.get("tags") or []) | set(tags or []))})
                return {"ergaenzt": _short_node(node)}
            kind = type if type in ("memory", "idea", "experience") else "memory"
            body = {"name": name.strip(), "type": kind, "content": content.strip(), "tags": list(tags or []),
                    "source": source, "epistemic_status": "hypothesis" if kind == "idea" else "ai_suggestion"}
            try:
                node = client.create_node(body)
            except BrainDuplicate as dup:
                return {"hinweis": "Im Brain gibt es schon ähnliche Einträge. Frag den Benutzer, ob du "
                                   "einen davon ergänzen sollst (update_id) oder trotzdem neu anlegen.",
                        "kandidaten": [_short_node(c.get("node", c)) for c in dup.candidates[:5]]}
            linked = []
            for rid in related_ids or []:
                try:
                    client.link({"source_id": node["id"], "target_id": rid, "type": "related_to",
                                 "origin": "astra", "confidence": 0.6})
                    linked.append(rid)
                except BrainError as exc:
                    log.info("Brain-Verknüpfung %s fehlgeschlagen: %s", rid, exc)
            return {"gespeichert": _short_node(node), "verknuepft": linked}
        return safe(run)

    @registry.tool(
        "brain_link",
        "Verknüpft zwei Einträge in ASTRA BRAIN (z. B. related_to, part_of, depends_on, supports).",
        properties={
            "source_id": {"type": "string", "description": "ID des ersten Eintrags"},
            "target_id": {"type": "string", "description": "ID des zweiten Eintrags"},
            "type": {"type": "string", "description": "Art der Beziehung (Standard related_to)"},
            "description": {"type": "string", "description": "Kurze Begründung"},
        },
        required=["source_id", "target_id"],
        status="verknüpft im Brain",
    )
    def brain_link(source_id: str, target_id: str, type: str = "related_to", description: str = "") -> Any:
        body = {"source_id": source_id, "target_id": target_id, "type": (type or "related_to").strip(),
                "origin": "astra", "confidence": 0.6}
        if description:
            body["description"] = description[:500]
        return safe(lambda: {"verknuepft": True, "beziehung": client.link(body)})

    if allow_execute:
        @registry.tool(
            "brain_functions",
            "Listet die im Brain hinterlegten Funktionen (Fähigkeiten), die ASTRA ausführen kann.",
            status="schaut ins Brain",
        )
        def brain_functions() -> Any:
            def run() -> Any:
                res = client.functions() or []
                out = []
                for f in res:
                    node, spec = f.get("node") or f, f.get("spec") or f
                    out.append({"id": node.get("id"), "name": node.get("name"),
                                "zweck": _cut(spec.get("purpose"), 200), "status": spec.get("status"),
                                "ausfuehrbar": f.get("executable")})
                return out[:40] or ["(keine Funktionen)"]
            return safe(run)

        @registry.tool(
            "brain_run_function",
            "Führt eine im Brain hinterlegte Funktion aus. Braucht das Brain eine Freigabe, "
            "wartet die Ausführung dort unter „Freigaben & Läufe“.",
            properties={
                "function_id": {"type": "string", "description": "ID der Funktion (aus brain_functions)"},
                "input": {"type": "object", "description": "Eingaben laut Beschreibung der Funktion"},
            },
            required=["function_id"],
            confirm=True,
            status="führt Brain-Funktion aus",
            preview=lambda a: {"vorschau": f"Brain-Funktion {a.get('function_id', '')} ausführen"},
        )
        def brain_run_function(function_id: str, input: dict | None = None) -> Any:
            def run() -> Any:
                status, res = client.execute(function_id, dict(input or {}))
                if status == 202 or (isinstance(res, dict) and res.get("status") == "pending_confirmation"):
                    return {"hinweis": "Wartet auf Freigabe im Brain (Freigaben & Läufe).",
                            "ausfuehrung": (res or {}).get("id")}
                return res
            return safe(run)

    return True
