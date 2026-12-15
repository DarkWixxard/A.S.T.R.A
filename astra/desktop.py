"""Desktop-App mit Tray-Icon (Plan 4.8).

``python -m astra --tray`` (oder Doppelklick auf ``ASTRA.pyw``):

- ASTRA läuft unsichtbar im Hintergrund, unten rechts sitzt das ASTRA-Icon in der Farbe des
  HUD-Themas (``web.theme``, Bilder aus ``assets/png``).
- Linksklick bzw. „HUD öffnen“ öffnet das HUD als eigenes App-Fenster (Edge/Chrome im
  ``--app``-Modus mit eigenem Profil unter ``data/browser-profile`` – Mikrofon-Freigabe bleibt
  gespeichert, Spracheingabe funktioniert). Ohne Edge/Chrome: Standardbrowser.
- Fenster schließen beendet ASTRA nicht: Erinnerungen, Timer und Hintergrund-Aufgaben laufen
  weiter und melden sich als Windows-Benachrichtigung am Tray-Icon.
- Menü: „Autostart mit Windows“ (Eintrag unter HKCU\\…\\Run, keine Admin-Rechte nötig),
  „Verknüpfung auf dem Desktop“ und „Beenden“.
- Läuft ASTRA schon, öffnet ein zweiter Start nur das Fenster.

pystray und winreg werden erst hier geladen, damit Tests und Server ohne Bildschirm laufen.
"""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any, Callable

from .config import Config

log = logging.getLogger("astra.desktop")

ROOT = Path(__file__).resolve().parent.parent
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "ASTRA"
THEMES = ("cyan", "gold", "violett", "rot", "smaragd", "eis", "magenta")


# ------------------------------------------------------------------ Hilfen
def hud_url(config: Config) -> str:
    host = str(config.web.get("host", "127.0.0.1"))
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"http://{host}:{int(config.web.get('port', 8765))}/"


def port_in_use(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def icon_path(theme: str) -> Path:
    theme = theme if theme in THEMES else "violett"
    path = ROOT / "assets" / "png" / f"astra-icon-{theme}-512.png"
    return path if path.exists() else ROOT / "assets" / "png" / "astra-icon-violett-512.png"


def find_app_browser() -> str | None:
    """Edge oder Chrome/Chromium für ein randloses App-Fenster."""
    for name in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    if sys.platform == "win32":
        for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"),
                     os.environ.get("LOCALAPPDATA")):
            if not base:
                continue
            for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
                candidate = Path(base) / rel
                if candidate.exists():
                    return str(candidate)
    return None


def open_hud(config: Config, *, launch: Callable[[list[str]], Any] | None = None,
             browser: str | None = "auto", fallback: Callable[[str], Any] = webbrowser.open) -> str:
    """Öffnet das HUD. Gibt zurück, wie: "app" oder "browser"."""
    url = hud_url(config)
    desk = config.section("desktop")
    exe = find_app_browser() if browser == "auto" else browser
    if desk.get("app_window", True) and exe:
        profile = config.resolve_path("data/browser-profile")
        profile.mkdir(parents=True, exist_ok=True)
        cmd = [exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1280,820",
               "--no-first-run", "--no-default-browser-check"]
        try:
            (launch or _launch)(cmd)
            return "app"
        except OSError as exc:
            log.warning("App-Fenster nicht startbar (%s) – nehme den Standardbrowser", exc)
    fallback(url)
    return "browser"


def _launch(cmd: list[str]) -> None:
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                     creationflags=flags if sys.platform == "win32" else 0)


def launcher_command() -> str:
    """Befehl für Autostart/Verknüpfung: pythonw (kein Konsolenfenster) + ASTRA.pyw."""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        exe = pythonw
    return f'"{exe}" "{ROOT / "ASTRA.pyw"}"'


# --------------------------------------------------------------- Autostart
class Autostart:
    """Autostart über HKCU\\…\\Run (nur Windows). winreg ist für Tests austauschbar."""

    def __init__(self, winreg: Any | None = None, command: str | None = None) -> None:
        self._winreg = winreg
        self.command = command or launcher_command()

    @staticmethod
    def supported() -> bool:
        return sys.platform == "win32"

    @property
    def reg(self) -> Any:
        if self._winreg is None:
            import winreg  # type: ignore[import-not-found]

            self._winreg = winreg
        return self._winreg

    def enabled(self) -> bool:
        reg = self.reg
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_READ) as key:
                value, _kind = reg.QueryValueEx(key, RUN_VALUE)
                return bool(value)
        except OSError:
            return False

    def set(self, on: bool) -> None:
        reg = self.reg
        with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
            if on:
                reg.SetValueEx(key, RUN_VALUE, 0, reg.REG_SZ, self.command)
            else:
                try:
                    reg.DeleteValue(key, RUN_VALUE)
                except OSError:
                    pass

    def toggle(self) -> bool:
        self.set(not self.enabled())
        return self.enabled()


# ------------------------------------------------------- Desktop-Verknüpfung
def make_ico(png: Path, target: Path) -> Path:
    from PIL import Image

    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(png) as img:
        img.save(target, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return target


SHORTCUT_PS = (
    "$d=[Environment]::GetFolderPath('Desktop');"
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'ASTRA.lnk'));"
    "$s.TargetPath=$env:ASTRA_TARGET;$s.Arguments=$env:ASTRA_ARGS;"
    "$s.WorkingDirectory=$env:ASTRA_DIR;$s.IconLocation=$env:ASTRA_ICON;"
    "$s.Description='A.S.T.R.A';$s.Save()"
)


def create_shortcut(config: Config, run: Callable[..., Any] = subprocess.run) -> None:
    """Legt ASTRA.lnk auf dem Desktop an (Windows). Pfade gehen als Umgebungsvariablen an
    PowerShell, nicht in den Befehlstext."""
    theme = str(config.web.get("theme", "violett"))
    ico = make_ico(icon_path(theme), config.resolve_path(f"data/astra-{theme}.ico"))
    exe = Path(sys.executable)
    if exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")
    env = {**os.environ, "ASTRA_TARGET": str(exe), "ASTRA_ARGS": f'"{ROOT / "ASTRA.pyw"}"',
           "ASTRA_DIR": str(ROOT), "ASTRA_ICON": str(ico)}
    run(["powershell", "-NoProfile", "-NonInteractive", "-Command", SHORTCUT_PS], env=env, check=True,
        capture_output=True, timeout=30)


# -------------------------------------------------------------------- Tray
class TrayApp:
    """Tray-Icon + Menü. ``pystray`` ist austauschbar (Tests)."""

    def __init__(self, config: Config, *, stop: Callable[[], None], pystray: Any | None = None,
                 autostart: Autostart | None = None, opener: Callable[[], Any] | None = None) -> None:
        self.config = config
        self._stop = stop
        self._pystray = pystray
        self.autostart = autostart if autostart is not None else (Autostart() if Autostart.supported() else None)
        self.opener = opener or (lambda: open_hud(config))
        self.icon: Any = None
        self.name = str(config.assistant.get("name", "ASTRA"))

    @property
    def tray(self) -> Any:
        if self._pystray is None:
            import pystray  # erst hier: braucht einen Bildschirm

            self._pystray = pystray
        return self._pystray

    # ------------------------------------------------------- Menü-Aktionen
    def open(self, *_a: Any) -> None:
        try:
            self.opener()
        except Exception:
            log.exception("HUD konnte nicht geöffnet werden")

    def toggle_autostart(self, *_a: Any) -> None:
        if self.autostart is None:
            return
        try:
            on = self.autostart.toggle()
            self.notify("Autostart ist jetzt an." if on else "Autostart ist jetzt aus.")
        except OSError as exc:
            self.notify(f"Autostart konnte nicht geändert werden: {exc}")

    def shortcut(self, *_a: Any) -> None:
        try:
            create_shortcut(self.config)
            self.notify("Verknüpfung „ASTRA“ liegt jetzt auf dem Desktop.")
        except Exception as exc:
            log.warning("Verknüpfung fehlgeschlagen: %s", exc)
            self.notify("Die Desktop-Verknüpfung konnte nicht angelegt werden.")

    def quit(self, *_a: Any) -> None:
        try:
            self._stop()
        finally:
            if self.icon is not None:
                self.icon.stop()

    def notify(self, text: str) -> None:
        if self.icon is not None:
            self.icon.notify(text, self.name)

    # ----------------------------------------------------------- Aufbau
    def menu(self) -> Any:
        tray = self.tray
        item = tray.MenuItem
        items = [item("HUD öffnen", self.open, default=True)]
        if self.autostart is not None:
            items.append(item("Autostart mit Windows", self.toggle_autostart,
                              checked=lambda _i: self.autostart.enabled()))
        if sys.platform == "win32":
            items.append(item("Verknüpfung auf dem Desktop", self.shortcut))
        items += [tray.Menu.SEPARATOR, item("Beenden", self.quit)]
        return tray.Menu(*items)

    def build(self) -> Any:
        from PIL import Image

        image = Image.open(icon_path(str(self.config.web.get("theme", "violett"))))
        image.load()
        self.icon = self.tray.Icon("astra", image, "A.S.T.R.A", menu=self.menu())
        return self.icon

    def run(self, setup: Callable[[Any], None] | None = None) -> None:
        icon = self.icon or self.build()

        def _setup(ic: Any) -> None:
            ic.visible = True
            if setup is not None:
                setup(ic)

        icon.run(setup=_setup)


# --------------------------------------------------------------------- Start
def run_desktop(config: Config, start_web: Callable[[], Any], notifier: Any | None = None,
                *, tray: TrayApp | None = None, opener: Callable[[], Any] | None = None) -> int:
    """Startet HUD-Server im Hintergrund und das Tray-Icon im Vordergrund (blockiert bis „Beenden“).

    start_web: startet den Server und gibt den uvicorn-Server zurück."""
    host = str(config.web.get("host", "127.0.0.1"))
    port = int(config.web.get("port", 8765))
    opener = opener or (lambda: open_hud(config))
    probe = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    if port_in_use(probe, port):
        # ASTRA läuft schon (z. B. per Autostart). Gleicher Code-Stand -> nur das Fenster öffnen,
        # älterer Stand (nach einem Update) -> alte Instanz beenden und neu starten.
        from . import instance

        result = instance.replace_outdated(config, hud_url(config), lambda: not port_in_use(probe, port, 0.2))
        if result != "replaced":
            if result == "stuck":
                log.warning("Ältere ASTRA-Instanz ließ sich nicht beenden – öffne ihr Fenster.")
            opener()
            return 0

    server = start_web()

    def stop() -> None:
        if server is not None:
            server.should_exit = True

    app = tray or TrayApp(config, stop=stop, opener=opener)
    from . import instance

    instance.register(config, app.quit)
    desk = config.section("desktop")
    if notifier is not None and desk.get("notifications", True):
        notifier.desktop_sender = app.notify

    def ready(_icon: Any) -> None:
        if desk.get("open_on_start", True):
            import time

            for _ in range(50):  # bis zu 5 s warten, bis der Server antwortet
                if port_in_use("127.0.0.1" if host in ("0.0.0.0", "::") else host, port, 0.2):
                    break
                time.sleep(0.1)
            app.open()

    try:
        app.run(setup=ready)
    finally:
        stop()
        instance.unregister(config)
    return 0
