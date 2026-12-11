#!/usr/bin/env bash
# ==========================================================
#  A.S.T.R.A Starter für macOS / Linux
#  ./start.sh          -> Web-HUD
#  ./start.sh voice    -> Sprachmodus
#  ./start.sh text     -> Text-Chat im Terminal
# ==========================================================
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "[ASTRA] Erstelle virtuelle Umgebung ..."
  python3 -m venv .venv
  source .venv/bin/activate
  pip install --upgrade pip
  pip install -r requirements.txt
else
  source .venv/bin/activate
fi

case "${1:-web}" in
  voice)
    pip install -q -r requirements-voice.txt
    python -m astra --voice ;;
  text)
    python -m astra ;;
  *)
    ( sleep 2; (command -v xdg-open >/dev/null && xdg-open http://127.0.0.1:8765) || (command -v open >/dev/null && open http://127.0.0.1:8765) ) >/dev/null 2>&1 &
    python -m astra --web ;;
esac
