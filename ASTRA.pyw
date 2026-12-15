"""Doppelklick-Start der Desktop-App (ohne Konsolenfenster): ASTRA mit Tray-Icon.

Entspricht  python -m astra --tray  – Ausgaben landen in data/astra-desktop.log.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

# Doppelklick startet das System-Python – die Pakete liegen aber in .venv (start.bat legt sie an)
_venv = ROOT / ".venv" / ("Scripts/pythonw.exe" if sys.platform == "win32" else "bin/python")
if _venv.exists() and Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
    import subprocess

    subprocess.Popen([str(_venv), str(ROOT / "ASTRA.pyw"), *sys.argv[1:]], cwd=str(ROOT))
    sys.exit(0)

if sys.stdout is None or sys.stderr is None:  # pythonw hat keine Konsole
    (ROOT / "data").mkdir(exist_ok=True)
    _log = open(ROOT / "data" / "astra-desktop.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log


def _message(text: str) -> None:
    print(text)
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text.strip(), "A.S.T.R.A", 0x10)


try:
    from astra.__main__ import main

    sys.exit(main(["--tray", *sys.argv[1:]]))
except SystemExit as exc:
    if exc.code not in (0, None) and not isinstance(exc.code, int):
        _message(str(exc.code))
    raise
except Exception as exc:  # noqa: BLE001 – sonst verschwindet der Fehler unsichtbar
    import traceback

    traceback.print_exc()
    _message(f"ASTRA konnte nicht starten:\n{exc}\n\nDetails: data/astra-desktop.log")
    sys.exit(1)
