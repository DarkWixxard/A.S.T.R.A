"""Web-HUD: Futuristische Oberfläche im Browser (http://127.0.0.1:8765).

Spracheingabe und -ausgabe laufen im Browser (Web Speech API) oder auf diesem Rechner:
Whisper (voice.web_stt) und Piper (voice.web_tts).

WebSocket-Protokoll (/ws), alles JSON:
  Browser -> Server: {"type": "message", "text": "...", "turn": 7}
                                                            turn ist freiwillig und steht dann auch in
                                                            allem, was zu dieser Nachricht zurückkommt
                     {"type": "confirm", "id": "...", "approved": true}
                     {"type": "reset"}
                     {"type": "stop"}                         laufende Antwort abbrechen
  Server -> Browser: {"type": "delta", "text": "..."}       Textstück der Antwort
                     {"type": "status", "text": "..."}      z. B. "denkt nach"
                     {"type": "done", "text": "..."}        Antwort komplett
                     {"type": "confirm_request", "id", "tool", "input"}
                     {"type": "notify", "text": "..."}      Timer etc.
                     {"type": "error", "text": "..."}
                     {"type": "history", "items": [{"role", "text"}]}  fortgesetztes Gespräch
                     {"type": "notify_backlog", "items": [{"text", "source", "created"}]}
                                                            verpasste Benachrichtigungen
                     {"type": "translation", "original", "text", "language", "lang", "active", "seconds"}
                                                            Übersetzung (siehe astra/translate.py)
                     {"type": "translate_mode", ...}   Dolmetscher an/aus bzw. Hinweis dazu
                     {"type": "research_*", ...}       Recherche-Dashboard (siehe astra/research.py)
                     {"type": "orte_*", ...}           Orte-Suche mit 3D-Karte (siehe astra/places.py)
                     {"type": "holo_*", ...}           3D-Hologramme (siehe astra/hologram.py)

Sicherheit: Das HUD bekommt bei jedem Serverstart ein zufälliges Token (als
<meta name="astra-token"> in index.html). /ws nimmt nur Verbindungen mit
diesem Token (?token=...) und vom eigenen Origin an, sonst Code 1008.
Zusätzlich werden nur bekannte Host-Header akzeptiert (Schutz vor DNS-Rebinding).

REST:  POST /api/stt               Aufnahme -> Text (lokal mit Whisper, Header X-Astra-Token)
       POST /api/tts               Text -> WAV (lokal mit Piper, Header X-Astra-Token)
       POST /api/upload            Bild/PDF anhängen (Header X-Astra-Token, X-Filename)
       GET /api/research          Verlauf der Recherchen
       GET /api/research/current  laufende Recherche (falls vorhanden)
       GET /api/research/{id}     eine gespeicherte Recherche
       GET /api/orte/current      letzte Orts- oder Wanderweg-Suche (Karte)
       GET /api/todos             ToDo-Liste; POST legt an, POST /api/todos/{id} ändert (X-Astra-Token)
       POST /api/orte/close       Karte schließen / POST /api/orte/reopen wieder zeigen (X-Astra-Token)
"""

from __future__ import annotations

import asyncio
import collections
import functools
import json
import logging
import os
import secrets
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from .. import hologram, instance
from ..brain import AstraBrain, friendly_error, provider_of
from ..config import PROJECT_ROOT, Config
from ..research import ResearchManager
from ..notify import Notifier
from ..privacy import local_only
from ..voice.tts import PiperUnavailable, PiperVoices
from ..wake import pattern_from_config

STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "static"
ASSETS_DIR = PROJECT_ROOT / "assets"
MAX_TTS_CHARS = 3000
LOOPBACK_HOSTS = ("127.0.0.1", "localhost")

log = logging.getLogger("astra.web")


def allowed_hosts(config: Config) -> set[str]:
    """Host-Namen, unter denen das HUD aufgerufen werden darf."""
    hosts = set(LOOPBACK_HOSTS)
    host = str(config.web.get("host", "127.0.0.1"))
    if host not in ("0.0.0.0", "::", ""):
        hosts.add(host)
    hosts.update(str(h) for h in config.web.get("extra_hosts", []) or [])
    return hosts


def allowed_origins(config: Config) -> set[str]:
    """Origins, von denen sich ein Browser mit /ws verbinden darf."""
    port = int(config.web.get("port", 8765))
    return {f"{scheme}://{host}:{port}" for host in allowed_hosts(config) for scheme in ("http", "https")}


def web_stt_mode(config: Config) -> str:
    """'server' = Whisper auf diesem Rechner, 'browser' = Spracherkennung des Browsers."""
    mode = str(config.voice.get("web_stt", "browser")).lower()
    return "server" if mode == "server" or local_only(config) else "browser"


def web_tts_mode(config: Config, piper: PiperVoices | None = None) -> str:
    """'server' = Piper auf diesem Rechner, 'browser' = Stimmen des Browsers.
    Nur-lokal-Modus: Piper, sobald es eingerichtet ist (sonst lokale Browser-Stimmen)."""
    if str(config.voice.get("web_tts", "browser")).lower() == "server":
        return "server"
    return "server" if local_only(config) and (piper or PiperVoices(config)).ready() else "browser"


def barge_mode(config: Config) -> str:
    """Ins Wort fallen (voice.ins_wort_fallen): 'an', 'astra' (nur mit Aktivierungswort) oder 'aus'."""
    value = str(config.voice.get("ins_wort_fallen", True)).strip().lower()
    if value in ("astra", "aktivierungswort"):
        return "astra"
    return "an" if value in ("true", "an", "ja", "on", "1") else "aus"


def _host_name(host_header: str) -> str:
    """'127.0.0.1:8765' -> '127.0.0.1', '[::1]:8765' -> '::1'."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


class Hub:
    """Merkt sich offene Verbindungen, um Benachrichtigungen (Timer) zu verteilen."""

    def __init__(self) -> None:
        self.sockets: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def notify(self, text: str) -> None:
        if self.loop is None:
            print(f"[ASTRA] {text}")
            return
        self.broadcast({"type": "notify", "text": text})

    def deliver(self, text: str, source: str = "") -> bool:
        """Zustellweg für den Benachrichtigungs-Ausgang: True, wenn ein HUD offen ist."""
        if self.loop is None or not self.sockets:
            return False
        self.broadcast({"type": "notify", "text": text, "source": source})
        return True

    def broadcast(self, payload: dict[str, Any]) -> None:
        """Schickt ein Ereignis an alle offenen HUD-Fenster (thread-sicher)."""
        if self.loop is None:
            return
        for ws in list(self.sockets):
            asyncio.run_coroutine_threadsafe(_safe_send(ws, payload), self.loop)


async def _safe_send(ws: WebSocket, payload: dict[str, Any]) -> None:
    try:
        await ws.send_json(payload)
    except Exception:  # Fenster wurde gerade geschlossen
        pass


def create_app(
    config: Config,
    brain_factory: Callable[[], AstraBrain],
    hub: Hub,
    research: ResearchManager | None = None,
    notifier: Notifier | None = None,
    transcriber: Any | None = None,
    tasks: Any | None = None,
    brain_view: Any | None = None,
    preload_stt: bool = False,
    preload_tts: bool = False,
    places: Any | None = None,
    holograms: hologram.HologramManager | None = None,
    todos: Any | None = None,
) -> FastAPI:
    app = FastAPI(title="A.S.T.R.A")
    holograms = holograms or hologram.HologramManager(hub.broadcast)
    if brain_view is None and research is not None:
        # Brain-Treffer direkt im Recherche-Dashboard, ohne Sprachmodell (astra/brain_view.py)
        from ..brain_view import create_brain_view

        brain_view = create_brain_view(config, research)
    token = secrets.token_urlsafe(32)
    app.state.ws_token = token
    hosts = allowed_hosts(config)
    origins = allowed_origins(config)

    @app.middleware("http")
    async def check_host(request, call_next):  # Schutz vor DNS-Rebinding
        if _host_name(request.headers.get("host", "")) not in hosts:
            log.warning("HTTP-Anfrage mit fremdem Host abgelehnt: %s", request.headers.get("host"))
            return PlainTextResponse("Unbekannter Host", status_code=400)
        return await call_next(request)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    if ASSETS_DIR.exists():
        app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")

    @app.get("/")
    async def index() -> HTMLResponse:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        meta = f'<meta name="astra-token" content="{token}">'
        html = html.replace("<head>", "<head>\n  " + meta, 1)
        # Versionsnummer an CSS/JS hängen, damit der Browser nach einem Update
        # nicht die alte Datei aus dem Cache nimmt
        for name in ("style.css", "app.js", "tts.js", "barge.js", "geo.js", "geo.css", "holo.js", "holo.css"):
            stamp = int((STATIC_DIR / name).stat().st_mtime)
            html = html.replace(f"/static/{name}\"", f"/static/{name}?v={stamp}\"")
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/api/version")
    async def version() -> JSONResponse:
        return JSONResponse({"stamp": instance.STAMP})

    @app.post("/api/shutdown")
    async def shutdown(request: Request) -> JSONResponse:
        # Nur mit dem Schlüssel aus data/astra-instance.json (fremde Webseiten kennen ihn nicht)
        if not instance.check_token(request.headers.get(instance.TOKEN_HEADER)):
            return JSONResponse({"ok": False}, status_code=403)
        return JSONResponse({"ok": instance.trigger_shutdown()})

    piper = PiperVoices(config)
    tts_mode = web_tts_mode(config, piper)
    if preload_tts and tts_mode == "server":
        threading.Thread(target=piper.preload, name="piper-vorladen", daemon=True).start()

    @app.get("/api/config")
    async def ui_config() -> JSONResponse:
        return JSONResponse({
            "name": config.assistant.get("name", "ASTRA"),
            "user_name": config.assistant.get("user_name", ""),
            "theme": config.web.get("theme", "violett"),
            "language": config.assistant.get("language", "de"),
            "wake_word": config.voice.get("wake_word", "astra"),
            "wake_pattern": pattern_from_config(config.voice),
            "web_voice": config.voice.get("web_voice", ""),
            "web_rate": config.voice.get("web_rate", 1.05),
            "web_pitch": config.voice.get("web_pitch", 1.0),
            "pause_seconds": config.voice.get("pause_seconds", 1.5),
            "sleep_after_seconds": config.web.get("schlaf_nach_sekunden", 120),
            "orb_size": config.web.get("kern_groesse", 75),
            "layout": (lambda v: v if v in ("raster", "frei", "mosaik") else "mosaik")(
                str(config.web.get("dashboard_layout", "mosaik")).strip().lower()),
            "view": "voll" if str(config.web.get("ansicht", "minimal")).strip().lower() == "voll" else "minimal",
            "wake_on_start": bool(config.web.get("aktivierungswort_beim_start", True)),
            "confirm": "fenster" if str(config.web.get("bestaetigung", "sprache")).strip().lower() == "fenster"
                       else "sprache",
            "provider": "Lokal" if provider_of(config) == "ollama" else provider_of(config).capitalize(),
            "local_only": local_only(config),
            "web_stt": web_stt_mode(config),
            "web_tts": tts_mode,
            "barge": barge_mode(config),
            "tts_langs": sorted(piper.others) if tts_mode == "server" else [],
            "orte": {
                "cesium_url": config.section("orte").get("cesium_url", ""),
                "satellit_url": config.section("orte").get("satellit_url", ""),
                # optional (kostenloses Cesium-ion-Konto, keine Zahlungsmethode): echte 3D-Gebäude
                "ion_token": os.environ.get("CESIUM_ION_TOKEN", ""),
            },
        })

    transcriber_box: dict[str, Any] = {}
    # Nur beim echten Start (run_web) vorladen – nicht in Tests: Dort lief sonst das echte
    # Whisper-Modell in einem Hintergrund-Thread an und Python stürzte beim Beenden ab
    if (preload_stt and web_stt_mode(config) == "server" and transcriber is None
            and config.voice.get("whisper_vorladen", True)):
        # Whisper gleich im Hintergrund laden – sonst wartet die erste Spracheingabe darauf
        from ..voice.transcriber import Transcriber

        transcriber_box["t"] = Transcriber(config)
        threading.Thread(target=transcriber_box["t"].preload, name="whisper-vorladen", daemon=True).start()

    @app.post("/api/stt")
    async def speech_to_text(request: Request) -> JSONResponse:
        """Lokale Spracherkennung für das HUD (voice.web_stt: "server")."""
        if not secrets.compare_digest(request.headers.get("x-astra-token", "").encode(), token.encode()):
            raise HTTPException(403, "Kein gültiges Token")
        if web_stt_mode(config) != "server":
            raise HTTPException(404, "Server-Spracherkennung ist aus (voice.web_stt)")
        audio = await request.body()
        if "t" not in transcriber_box:
            from ..voice.transcriber import Transcriber

            transcriber_box["t"] = transcriber or Transcriber(config)
        from ..voice.transcriber import TranscriberUnavailable

        try:
            text = await asyncio.to_thread(transcriber_box["t"].transcribe, audio)
        except TranscriberUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(413, str(exc)) from exc
        except Exception as exc:
            log.exception("Spracherkennung fehlgeschlagen")
            raise HTTPException(500, "Spracherkennung fehlgeschlagen") from exc
        return JSONResponse({"text": text})

    @app.post("/api/tts")
    async def text_to_speech(request: Request) -> Response:
        """Lokale Sprachausgabe für das HUD (voice.web_tts: "server"). Body: {text, lang?, tempo?}."""
        if not secrets.compare_digest(request.headers.get("x-astra-token", "").encode(), token.encode()):
            raise HTTPException(403, "Kein gültiges Token")
        if tts_mode != "server":
            raise HTTPException(404, "Server-Sprachausgabe ist aus (voice.web_tts)")
        try:
            body = await request.json()
            text, lang = str(body["text"]), str(body.get("lang") or "") or None
            tempo = min(2.0, max(0.5, float(body.get("tempo") or 1.0)))
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise HTTPException(400, "Ungültige Anfrage") from exc
        if len(text) > MAX_TTS_CHARS:
            raise HTTPException(413, "Text zu lang.")
        try:
            wav = await asyncio.to_thread(piper.wav, text, lang, tempo)
        except PiperUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        except Exception as exc:
            log.exception("Sprachausgabe mit Piper fehlgeschlagen")
            raise HTTPException(500, "Sprachausgabe fehlgeschlagen") from exc
        if not wav:
            return Response(status_code=204)
        return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @app.get("/api/research")
    async def research_history() -> JSONResponse:
        return JSONResponse(research.history() if research else [])

    @app.get("/api/research/current")
    async def research_current() -> JSONResponse:
        if not research or not research.current:
            return JSONResponse(None)
        job = research.current
        return JSONResponse({k: job[k] for k in ("id", "thema", "titel", "bloecke", "quellen", "fazit", "status")}
                            | {"laeuft": research.running, "start": job["start"]})

    @app.get("/api/research/{rid}")
    async def research_item(rid: str) -> JSONResponse:
        data = research.load(rid) if research else None
        if data is None:
            raise HTTPException(404, "Recherche nicht gefunden")
        return JSONResponse(data)

    @app.get("/api/orte/current")
    async def places_current() -> JSONResponse:
        """Letzte Ortssuche (für ein neu geöffnetes HUD-Fenster)."""
        if places is None or not places.current:
            return JSONResponse(None)
        return JSONResponse({**places.current, "offen": places.open})

    @app.post("/api/orte/close")
    async def places_close(request: Request) -> JSONResponse:
        """Karte per Sprachbefehl im HUD geschlossen -> auch andere Fenster schließen."""
        _check_token(request)
        return JSONResponse({"ok": places.close() if places is not None else False})

    @app.post("/api/orte/fokus/{nr}")
    async def places_focus(nr: int, request: Request) -> JSONResponse:
        """Klick auf einen Treffer im HUD -> „Route dorthin“ meint dann diesen Ort."""
        _check_token(request)
        if places is None:
            raise HTTPException(404, "Keine Orte-Suche")
        from ..places import PlacesError

        try:
            places.focus(nr)
        except PlacesError as exc:
            raise HTTPException(404, str(exc)) from exc
        return JSONResponse({"ok": True})

    @app.post("/api/orte/reopen")
    async def places_reopen(request: Request) -> JSONResponse:
        _check_token(request)
        return JSONResponse({"ok": places.reopen() if places is not None else False})

    @app.post("/api/upload")
    async def upload(request: Request) -> JSONResponse:
        """Bild oder PDF für "look_at_image" ablegen; Antwort: {"ref": "upload:..."}."""
        if not secrets.compare_digest(request.headers.get("x-astra-token", "").encode(), token.encode()):
            raise HTTPException(403, "Kein gültiges Token")
        from ..vision import MAX_BYTES, Uploads, VisionError

        if int(request.headers.get("content-length") or 0) > MAX_BYTES:
            raise HTTPException(413, "Datei ist zu groß (höchstens 15 MB).")
        data = await request.body()
        name = Path(urllib.parse.unquote(request.headers.get("x-filename", "bild.png"))).name
        try:
            ref = Uploads.from_config(config).save(data, name)
        except VisionError as exc:
            raise HTTPException(400, str(exc)) from exc
        return JSONResponse({"ref": ref})

    hud_log_times: list[float] = []

    @app.post("/api/log")
    async def hud_log(request: Request) -> dict:
        """Fehler und Hinweise aus dem HUD (Browser) in die Logdatei schreiben."""
        _check_token(request)
        now = time.time()
        hud_log_times[:] = [t for t in hud_log_times if now - t < 60]
        if len(hud_log_times) >= 60:              # höchstens 60 Einträge pro Minute
            return {"ok": False}
        hud_log_times.append(now)
        try:
            data = await request.json()
        except Exception:  # noqa: BLE001
            return {"ok": False}
        level = {"error": logging.ERROR, "warn": logging.WARNING}.get(str(data.get("level")), logging.INFO)
        text = str(data.get("text", ""))[:2000]
        logging.getLogger("astra.hud").log(level, "%s", text)
        return {"ok": True}

    def _check_token(request: Request) -> None:
        if not secrets.compare_digest(request.headers.get("x-astra-token", "").encode(), token.encode()):
            raise HTTPException(403, "Kein gültiges Token")

    @app.get("/api/activity")
    async def activity(request: Request) -> JSONResponse:
        """Aufgaben, Erinnerungen und letzte Meldungen für das Panel im HUD."""
        _check_token(request)
        from ..scheduler import describe as describe_reminder

        storage = tasks.storage if tasks is not None else (notifier.storage if notifier is not None else None)
        if storage is None:
            return JSONResponse({"aufgaben": [], "erinnerungen": [], "meldungen": []})
        return JSONResponse({
            "aufgaben": [task_payload(t) for t in storage.tasks(limit=20)] if tasks is not None else [],
            "erinnerungen": [describe_reminder(r) for r in storage.reminders("offen")][:20],
            "meldungen": [{"text": n["text"], "quelle": n["source"], "zeit": n["created"]}
                          for n in storage.recent_notifications(15)],
        })

    @app.get("/api/todos")
    async def todo_items(request: Request) -> JSONResponse:
        _check_token(request)
        return JSONResponse(todos.items() if todos is not None else [])

    async def _todo_change(request: Request, change: Callable[[dict], Any]) -> JSONResponse:
        """Klick in der ToDo-Liste im HUD; danach bekommen alle Fenster den neuen Stand."""
        _check_token(request)
        if todos is None:
            raise HTTPException(404, "Keine ToDo-Liste")
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("Ungültige Anfrage")
            result = change(body)
        except ValueError as exc:  # auch TodoError und kaputtes JSON
            raise HTTPException(400, str(exc)) from exc
        return JSONResponse(result)

    @app.post("/api/todos")
    async def todo_add(request: Request) -> JSONResponse:
        return await _todo_change(request, lambda body: todos.add([body]))

    @app.post("/api/todos/aufraeumen")
    async def todo_clear(request: Request) -> JSONResponse:
        return await _todo_change(request, lambda body: {"entfernt": todos.clear_done()})

    @app.post("/api/todos/{todo_id}")
    async def todo_update(todo_id: int, request: Request) -> JSONResponse:
        return await _todo_change(request, lambda body: todos.update(
            todo_id, **{k: body[k] for k in ("text", "art", "faellig", "status") if k in body}))

    @app.post("/api/tasks/{task_id}/cancel")
    async def cancel_task(task_id: int, request: Request) -> JSONResponse:
        _check_token(request)
        if tasks is None:
            raise HTTPException(404, "Keine Hintergrund-Aufgaben")
        return JSONResponse({"ok": tasks.cancel(task_id)})

    @app.websocket("/ws")
    async def websocket(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        given = ws.query_params.get("token", "")
        host_ok = _host_name(ws.headers.get("host", "")) in hosts
        origin_ok = origin is None or origin.lower() in origins
        token_ok = secrets.compare_digest(given.encode(), token.encode())
        if not (host_ok and origin_ok and token_ok):
            log.warning("WebSocket abgelehnt (Origin=%s, Token %s)", origin, "ok" if token_ok else "falsch/fehlt")
            await ws.close(code=1008)
            return
        await ws.accept()
        hub.loop = asyncio.get_running_loop()
        hub.sockets.add(ws)
        loop = asyncio.get_running_loop()
        if notifier is not None:  # was ankam, während kein HUD offen war
            missed = notifier.pending()
            if missed:
                await ws.send_json({"type": "notify_backlog", "items": [
                    {"text": n["text"], "source": n["source"], "created": n["created"]} for n in missed]})
                notifier.storage.mark_delivered([n["id"] for n in missed])
        brain = brain_factory()
        briefing = None
        if research is not None and getattr(brain, "registry", None) is not None:
            # „Gib mir ein Briefing“ -> direkt ins Dashboard, ohne Sprachmodell (astra/briefing.py)
            from ..briefing import create_briefing

            briefing = create_briefing(config, research, brain.registry)
        if hasattr(brain, "history"):
            items = brain.history()
            if items:  # fortgesetztes Gespräch nach einem Neustart im HUD anzeigen
                await ws.send_json({"type": "history", "items": items})
        pending: dict[str, asyncio.Future] = {}
        busy = asyncio.Lock()

        # Postausgang: Die Reihenfolge steht schon beim Absenden fest (auch aus dem Gehirn-Thread).
        # Sonst überholt „done“ bei sehr schnellen Antworten das letzte Textstück.
        outbox: collections.deque[dict[str, Any]] = collections.deque()
        sending = asyncio.Lock()

        async def flush() -> None:
            async with sending:
                while outbox:
                    await ws.send_json(outbox.popleft())

        class Turn:
            """Eine Nachricht und alles, was zu ihr zurückgeht – mit der Nummer aus dem HUD, damit
            es Nachzügler einer unterbrochenen Antwort erkennt."""

            def __init__(self, number: Any = None) -> None:
                self.extra = {"turn": number} if isinstance(number, int) else {}
                self.stopped = False

            async def emit(self, payload: dict[str, Any]) -> None:
                outbox.append({**payload, **self.extra})
                await flush()

            def send(self, payload: dict[str, Any]) -> None:
                outbox.append({**payload, **self.extra})
                asyncio.run_coroutine_threadsafe(flush(), loop)

        def confirm(turn: Turn, tool: str, data: dict) -> bool:
            if turn.stopped:
                return False
            req_id = uuid.uuid4().hex
            fut: asyncio.Future = loop.create_future()
            loop.call_soon_threadsafe(pending.__setitem__, req_id, fut)
            turn.send({"type": "confirm_request", "id": req_id, "tool": tool, "input": data})
            try:
                return bool(asyncio.run_coroutine_threadsafe(
                    asyncio.wait_for(fut, timeout=120), loop).result())
            except Exception:
                return False
            finally:
                loop.call_soon_threadsafe(pending.pop, req_id, None)

        async def remember(user_text: str, reply: str) -> None:
            # Ins Gespräch eintragen, sobald keine andere Antwort mehr läuft
            if hasattr(brain, "note_exchange"):  # damit Rückfragen den Zusammenhang kennen
                async with busy:
                    brain.note_exchange(user_text, reply)

        async def fast_path(text: str, turn: Turn) -> bool:
            """Briefing, Hologramme und Brain-Ansicht kommen ohne Gemini aus – sie warten deshalb
            auch nicht, bis eine gerade laufende Gemini-Antwort fertig ist."""
            if briefing is not None and briefing.match(text):
                status, run, name = "stellt dein Briefing zusammen", briefing.show, "Briefing"
            elif objekt := hologram.match(text):
                status, name = "projiziert Hologramm", "Hologramm"
                run = lambda: {"fazit": holograms.show(objekt, speak=True)["text"]}  # noqa: E731
            else:
                query = brain_view.match(text) if brain_view is not None else None
                if not query:
                    return False
                status, name = "durchsucht das Brain", "Brain-Ansicht"
                run = lambda: brain_view.show(query)  # noqa: E731
            await turn.emit({"type": "status", "text": status})
            try:
                result = await asyncio.to_thread(run)
                job = asyncio.create_task(remember(text, result["fazit"]))
                tasks.add(job)
                job.add_done_callback(tasks.discard)
            except Exception as exc:  # noqa: BLE001
                log.exception("%s fehlgeschlagen", name)
                await turn.emit({"type": "error", "text": f"{name} fehlgeschlagen: {exc}"})
            await turn.emit({"type": "done", "text": "", "fast": True})
            return True

        async def translate(text: str, turn: Turn) -> bool:
            async with busy:  # der Reihe nach, damit die Sätze nicht durcheinandergeraten
                if turn.stopped:
                    await turn.emit({"type": "done", "text": ""})
                    return True
                try:
                    outcome = await asyncio.to_thread(
                        brain.translate, text, lambda s: turn.send({"type": "status", "text": s}))
                except Exception as exc:  # noqa: BLE001
                    log.exception("Übersetzung fehlgeschlagen")
                    await turn.emit({"type": "error", "text": friendly_error(exc)})
                    return True
                if outcome is None:  # Dolmetscher ging gerade aus
                    return False
                if outcome.kind != "cancelled":
                    await turn.emit(outcome.payload())
                await turn.emit({"type": "done", "text": ""})
            return True

        async def handle_message(text: str, turn: Turn) -> None:
            # WhatsApp: weder ins Log noch über fast_path in den Gesprächsverlauf der KI
            is_private = getattr(brain, "is_private", None)
            private = bool(is_private and is_private(text))
            log.info("Nachricht: %s", "(WhatsApp)" if private else text[:200].replace("\n", " "))
            # Übersetzer zuerst: Läuft der Dolmetscher, ist auch „Was steht heute an?“ nur ein Satz
            wants_translation = getattr(brain, "wants_translation", None)
            if not private and wants_translation and wants_translation(text) and await translate(text, turn):
                return
            if not private and await fast_path(text, turn):
                return
            async with busy:
                if turn.stopped:  # abgebrochen, während sie noch auf die vorige Antwort wartete
                    await turn.emit({"type": "done", "text": ""})
                    return

                def report(kind: str, piece: str) -> None:
                    # brain.ask löscht das Abbruch-Signal am Anfang – kam es genau davor, hier nachholen
                    if turn.stopped and hasattr(brain, "cancel"):
                        brain.cancel()
                    turn.send({"type": kind, "text": piece})

                try:
                    reply = await asyncio.to_thread(
                        brain.ask,
                        text,
                        functools.partial(report, "delta"),
                        functools.partial(report, "status"),
                        functools.partial(confirm, turn),
                    )
                    await turn.emit({"type": "done", "text": reply})
                except Exception as exc:
                    log.exception("Antwort auf „%s“ fehlgeschlagen", "(WhatsApp)" if private else text[:80])
                    await turn.emit({"type": "error", "text": friendly_error(exc)})

        tasks: set[asyncio.Task] = set()
        turns: dict[asyncio.Task, Turn] = {}
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind = msg.get("type")
                if kind == "message" and str(msg.get("text", "")).strip():
                    turn = Turn(msg.get("turn"))
                    task = asyncio.create_task(handle_message(str(msg["text"]).strip(), turn))
                    tasks.add(task)
                    turns[task] = turn
                    task.add_done_callback(lambda t: turns.pop(t, None))
                    task.add_done_callback(tasks.discard)
                elif kind == "confirm":
                    fut = pending.get(msg.get("id", ""))
                    if fut and not fut.done():
                        fut.set_result(bool(msg.get("approved")))
                elif kind == "stop":
                    for turn in turns.values():
                        turn.stopped = True
                    if hasattr(brain, "cancel"):
                        brain.cancel()
                    for fut in pending.values():  # offene Rückfrage = abgelehnt
                        if not fut.done():
                            fut.set_result(False)
                elif kind == "reset":
                    brain.reset()
                    await ws.send_json({"type": "status", "text": "neues Gespräch"})
        except WebSocketDisconnect as exc:
            log.info("HUD-Verbindung getrennt (Code %s)", getattr(exc, "code", "?"))
        finally:
            hub.sockets.discard(ws)
            for fut in pending.values():
                if not fut.done():
                    fut.set_result(False)

    return app


def task_payload(task: dict[str, Any]) -> dict[str, Any]:
    """Aufgabe im selben Format wie die WebSocket-Ereignisse {"type": "task"}."""
    state = task.get("state") or {}
    return {"id": task["id"], "kind": task["kind"], "goal": task["goal"], "status": task["status"],
            "progress": float(state.get("_progress", 1.0 if task["status"] == "done" else 0.0)),
            "text": task.get("result") if task["status"] in ("done", "failed") else state.get("_text", ""),
            "file": state.get("file", ""), "updated": task["updated"]}


def run_web(
    config: Config,
    brain_factory: Callable[[], AstraBrain],
    hub: Hub,
    research: ResearchManager | None = None,
    notifier: Notifier | None = None,
    tasks: Any | None = None,
    background: bool = False,
    places: Any | None = None,
    holograms: hologram.HologramManager | None = None,
    todos: Any | None = None,
) -> Any:
    """Startet das HUD. background=True (Desktop-App): Server läuft in einem eigenen Thread,
    zurück kommt der uvicorn-Server (``server.should_exit = True`` beendet ihn)."""
    import uvicorn

    host = config.web.get("host", "127.0.0.1")
    port = int(config.web.get("port", 8765))
    app = create_app(config, brain_factory, hub, research, notifier, tasks=tasks, places=places,
                     holograms=holograms, todos=todos, preload_stt=True, preload_tts=True)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
    if not background:
        from ..desktop import hud_url, port_in_use

        probe = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        if port_in_use(probe, port):
            # Eine ältere ASTRA belegt den Port noch (z. B. die Desktop-App im Hintergrund)
            result = instance.replace_outdated(config, hud_url(config), lambda: not port_in_use(probe, port, 0.2))
            if result == "same":
                print(f"\n  ASTRA läuft schon (gleicher Stand):  http://{host}:{port}\n")
                return None
            if result == "stuck":
                print(f"\n  Port {port} ist belegt und die alte ASTRA ließ sich nicht beenden.\n"
                      "  Bitte im Task-Manager python.exe / pythonw.exe beenden und neu starten.\n")
                return None
            print("  Ältere ASTRA-Instanz beendet – starte neu.")
        instance.register(config, lambda: setattr(server, "should_exit", True))
        print(f"\n  A.S.T.R.A HUD läuft auf  http://{host}:{port}\n")
        try:
            server.run()
        finally:
            instance.unregister(config)
        return None
    threading.Thread(target=server.run, name="astra-web", daemon=True).start()
    return server
