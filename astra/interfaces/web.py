"""Web-HUD: Futuristische Oberfläche im Browser (http://127.0.0.1:8765).

Spracheingabe und -ausgabe laufen hier direkt im Browser (Web Speech API),
deshalb sind für diesen Modus keine Audio-Pakete in Python nötig.

WebSocket-Protokoll (/ws), alles JSON:
  Browser -> Server: {"type": "message", "text": "..."}
                     {"type": "confirm", "id": "...", "approved": true}
                     {"type": "reset"}
  Server -> Browser: {"type": "delta", "text": "..."}       Textstück der Antwort
                     {"type": "status", "text": "..."}      z. B. "denkt nach"
                     {"type": "done", "text": "..."}        Antwort komplett
                     {"type": "confirm_request", "id", "tool", "input"}
                     {"type": "notify", "text": "..."}      Timer etc.
                     {"type": "error", "text": "..."}
                     {"type": "research_*", ...}       Recherche-Dashboard (siehe astra/research.py)

REST:  GET /api/research          Verlauf der Recherchen
       GET /api/research/current  laufende Recherche (falls vorhanden)
       GET /api/research/{id}     eine gespeicherte Recherche
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..brain import AstraBrain, friendly_error, provider_of
from ..config import PROJECT_ROOT, Config
from ..research import ResearchManager

STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "static"
ASSETS_DIR = PROJECT_ROOT / "assets"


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
) -> FastAPI:
    app = FastAPI(title="A.S.T.R.A")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    if ASSETS_DIR.exists():
        app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/config")
    async def ui_config() -> JSONResponse:
        return JSONResponse({
            "name": config.assistant.get("name", "ASTRA"),
            "user_name": config.assistant.get("user_name", ""),
            "theme": config.web.get("theme", "violett"),
            "language": config.assistant.get("language", "de"),
            "wake_word": config.voice.get("wake_word", "astra"),
            "web_voice": config.voice.get("web_voice", ""),
            "web_rate": config.voice.get("web_rate", 1.05),
            "web_pitch": config.voice.get("web_pitch", 1.0),
            "pause_seconds": config.voice.get("pause_seconds", 1.5),
            "sleep_after_seconds": config.web.get("schlaf_nach_sekunden", 120),
            "provider": provider_of(config).capitalize(),
        })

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

    @app.websocket("/ws")
    async def websocket(ws: WebSocket) -> None:
        await ws.accept()
        hub.loop = asyncio.get_running_loop()
        hub.sockets.add(ws)
        loop = asyncio.get_running_loop()
        brain = brain_factory()
        pending: dict[str, asyncio.Future] = {}
        busy = asyncio.Lock()

        def send(payload: dict[str, Any]) -> None:
            asyncio.run_coroutine_threadsafe(ws.send_json(payload), loop)

        def confirm(tool: str, data: dict) -> bool:
            req_id = uuid.uuid4().hex
            fut: asyncio.Future = loop.create_future()
            loop.call_soon_threadsafe(pending.__setitem__, req_id, fut)
            send({"type": "confirm_request", "id": req_id, "tool": tool, "input": data})
            try:
                return bool(asyncio.run_coroutine_threadsafe(
                    asyncio.wait_for(fut, timeout=120), loop).result())
            except Exception:
                return False
            finally:
                loop.call_soon_threadsafe(pending.pop, req_id, None)

        async def handle_message(text: str) -> None:
            async with busy:
                try:
                    reply = await asyncio.to_thread(
                        brain.ask,
                        text,
                        lambda t: send({"type": "delta", "text": t}),
                        lambda s: send({"type": "status", "text": s}),
                        confirm,
                    )
                    await ws.send_json({"type": "done", "text": reply})
                except Exception as exc:
                    await ws.send_json({"type": "error", "text": friendly_error(exc)})

        tasks: set[asyncio.Task] = set()
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind = msg.get("type")
                if kind == "message" and str(msg.get("text", "")).strip():
                    task = asyncio.create_task(handle_message(str(msg["text"]).strip()))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                elif kind == "confirm":
                    fut = pending.get(msg.get("id", ""))
                    if fut and not fut.done():
                        fut.set_result(bool(msg.get("approved")))
                elif kind == "reset":
                    brain.reset()
                    await ws.send_json({"type": "status", "text": "neues Gespräch"})
        except WebSocketDisconnect:
            pass
        finally:
            hub.sockets.discard(ws)
            for fut in pending.values():
                if not fut.done():
                    fut.set_result(False)

    return app


def run_web(
    config: Config,
    brain_factory: Callable[[], AstraBrain],
    hub: Hub,
    research: ResearchManager | None = None,
) -> None:
    import uvicorn

    host = config.web.get("host", "127.0.0.1")
    port = int(config.web.get("port", 8765))
    print(f"\n  A.S.T.R.A HUD läuft auf  http://{host}:{port}\n")
    uvicorn.run(create_app(config, brain_factory, hub, research), host=host, port=port, log_level="warning")
