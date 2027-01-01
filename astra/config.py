"""Lädt config.yaml und .env und stellt die Einstellungen als Objekt bereit."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"

DEFAULTS: dict[str, Any] = {
    "assistant": {
        "name": "ASTRA",
        "user_name": "",
        "language": "de",
        "personality": "",
    },
    "provider": "gemini",
    "gemini": {
        "model": "gemini-flash-latest",
        # None = eingebaute Reserveliste (gemini_models.DEFAULT_RESERVES), [] = keine Reserve
        "reserve_modelle": None,
        "max_output_tokens": 8192, "timeout_sekunden": 180,
        "web_search": True,
    },
    "claude": {
        "model": "claude-opus-5-5",
        "effort": "low",
        "max_tokens": 64000,
        "web_search": True,
        "web_search_max_uses": 5,
        "fallbacks": True,
    },
    "ollama": {
        "url": "http://127.0.0.1:11434",
        "model": "qwen3:8b",
        "num_ctx": 16384,
        "temperature": 0.6,
        "think": False,
        "web_search": True,
        "timeout": 300,
        "vision_model": "",
    },
    "vision": {"engine": "auto", "model": "", "upload_path": "data/uploads"},
    "search": {"searxng_url": ""},
    "privacy": {"local_only": False},
    "uebersetzer": {"modell": "", "aus_nach_minuten": 10},
    "voice": {
        "stt_engine": "google",
        "whisper_model": "small",
        "whisper_vorladen": True,
        "whisper_genauigkeit": 5,
        "whisper_woerter": [],
        "tts_engine": "edge",
        "edge_voice": "de-DE-SeraphinaMultilingualNeural",
        "edge_rate": "+5%",
        "piper_model": "",
        "piper_stimmen": {},
        "web_stt": "browser",
        "web_tts": "browser",
        "piper_speed": 1.0,
        "wake_word": "astra",
        "wake_word_variants": ["aster", "astro", "estra", "austra", "astral"],
        "follow_up_seconds": 8,
        "ins_wort_fallen": True,
    },
    "tools": {
        "shell": True,
        "confirm_shell": True,
        "confirm_file_write": True,
        "file_root": "~",
        "confirm_file_read": False,
        "blocked_paths": [],
        "app_allowlist": [],
        "fetch_max_chars": 15000,
        "fetch_allow_private": False,
        "default_location": "Berlin",
    },
    "memory": {"path": "data/memory.json", "embeddings": "auto", "embed_model": "bge-m3",
               "prompt_all_below": 40, "prompt_top_k": 12, "auto_extract": True},
    "storage": {"path": "data/astra.db"},
    "scheduler": {"heartbeat_minutes": 5},
    "notifications": {"desktop": True, "desktop_always": False, "ntfy_url": ""},
    "context": {"max_chars": 60000, "keep_turns": 4, "summary_model": "", "resume_hours": 12},
    "logging": {"path": "data/logs", "level": "INFO", "audit": True, "konsole": True, "tage": 30},
    "web": {"host": "127.0.0.1", "port": 8765, "theme": "violett", "extra_hosts": [],
            "schlaf_nach_sekunden": 120, "ansicht": "minimal", "kern_groesse": 75, "dashboard_layout": "mosaik",
            "aktivierungswort_beim_start": True, "bestaetigung": "sprache"},
    "nextcloud": {
        "url": "",
        "user": "astra",
        "ca_file": "",
        "calendars": [],
        "folders": [],
        "timezone": "Europe/Berlin",
        "refresh_minutes": 10,
        "reminder_minutes": 15,
        "cache_path": "data/cache/nextcloud",
        "write": False,
        "write_calendar": "",
        "write_tasklist": "",
    },
    "mail": {
        "imap_host": "",
        "imap_port": 993,
        "user": "",
        "folders": ["INBOX"],
        "ca_file": "",
        "allow_cloud": False,
        "address": "",
        "drafts_folder": "Drafts",
        "smtp_host": "",
        "smtp_port": 465,
        "smtp_starttls": False,
        "allow_send": False,
        "send_allowlist": [],
    },
    "briefing": {"aktiv": True, "inhalte": None, "mail_tage": 3,
                 "nachrichten_feed": "https://www.tagesschau.de/xml/rss2/", "nachrichten_anzahl": 3},
    "brain": {"enabled": False, "url": "http://127.0.0.1:8000", "ca_file": "", "timeout": 15,
              "functions": False, "dashboard": True, "schnellsuche": True, "ansicht_treffer": 30},
    "spotify": {"enabled": True, "client_id": "", "redirect_port": 8888, "token_path": "data/spotify_token.json"},
    "whatsapp": {"enabled": True, "landesvorwahl": "49"},
    "desktop": {"app_window": True, "open_on_start": True, "notifications": True},
    "agents": {
        "research": {"max_queries": 4, "max_pages": 8, "min_sources": 5, "max_minutes": 20,
                     "page_chars": 6000, "model": "", "path": "data/reports"},
    },
    "schreibtisch": {"aktiv": True, "url": "http://schreibtisch.local", "timeout": 5},
    "wled": {"aktiv": True, "url": "", "timeout": 5},
    "orte": {
        "aktiv": True,
        "heimat": "",
        "radius_km": 3,
        "max_treffer": 20,
        "google_bewertungen": True,
        "google_tageslimit": 25,
        "route_von_zuhause": True,
        "sehenswert_radius_km": 10,
        "wander_radius_km": 5,
        "wander_max_treffer": 12,
        "wander_max_km": 30,
        "wander_tempo_kmh": 4,
        "hoehen_url": "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
        "nominatim_url": "https://nominatim.openstreetmap.org",
        "overpass_urls": ["https://overpass-api.de/api/interpreter",
                          "https://overpass.kumi.systems/api/interpreter",
                          "https://overpass.private.coffee/api/interpreter"],
        "routing_url": "https://routing.openstreetmap.de",
        "routing_fallback_url": "https://router.project-osrm.org",
        "satellit_url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "cesium_url": "https://cdn.jsdelivr.net/npm/cesium@1.148.1/Build/Cesium/",
        "path": "data/orte",
    },
    "research": {
        "model": "",
        "modus": "spar",
        "unterthemen": 4,
        "max_bloecke": 16,
        "timeout_sekunden": 600,
        "modelle": [],
        "max_minuten": 15,
        "ohne_websuche_notfalls": True,
        "brain_zuerst": True,
        "brain_treffer": 6,
        "parallel": 1,
        "bilder": True,
        "bilder_anzahl": 3,
        "videos": True,
        "videos_anzahl": 2,
        "path": "data/research",
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


@dataclass
class Config:
    data: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS))
    stamp: str = ""              # Prüfsumme der config.yaml beim Laden (siehe config_stamp)

    def section(self, name: str) -> dict[str, Any]:
        return self.data.get(name, {})

    @property
    def assistant(self) -> dict[str, Any]:
        return self.section("assistant")

    @property
    def claude(self) -> dict[str, Any]:
        return self.section("claude")

    @property
    def voice(self) -> dict[str, Any]:
        return self.section("voice")

    @property
    def tools(self) -> dict[str, Any]:
        return self.section("tools")

    @property
    def memory(self) -> dict[str, Any]:
        return self.section("memory")

    @property
    def web(self) -> dict[str, Any]:
        return self.section("web")

    def resolve_path(self, value: str) -> Path:
        """Relative Pfade beziehen sich auf den Projektordner, ~ auf den Benutzerordner."""
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path


# Persönliche Angaben dürfen statt in config.yaml auch in der .env stehen (die wird nie
# hochgeladen). Ist dort ein Wert gesetzt, gilt er – egal, was in config.yaml steht.
# (Name in der .env, Abschnitt, Schlüssel, Liste?)  Listen: durch Kommas getrennt.
ENV_OVERRIDES: list[tuple[str, str, str, bool]] = [
    ("ASTRA_USER_NAME", "assistant", "user_name", False),
    ("ASTRA_LOCATION", "tools", "default_location", False),
    ("ASTRA_HOME", "orte", "heimat", False),
    ("NEXTCLOUD_URL", "nextcloud", "url", False),
    ("NEXTCLOUD_USER", "nextcloud", "user", False),
    ("NEXTCLOUD_FOLDERS", "nextcloud", "folders", True),
    ("NEXTCLOUD_CALENDARS", "nextcloud", "calendars", True),
    ("NEXTCLOUD_WRITE_CALENDAR", "nextcloud", "write_calendar", False),
    ("MAIL_USER", "mail", "user", False),
    ("MAIL_ADDRESS", "mail", "address", False),
    ("MAIL_IMAP_HOST", "mail", "imap_host", False),
    ("MAIL_SMTP_HOST", "mail", "smtp_host", False),
    ("MAIL_SEND_ALLOWLIST", "mail", "send_allowlist", True),
    ("SPOTIFY_CLIENT_ID", "spotify", "client_id", False),
    ("WLED_URL", "wled", "url", False),
    ("NTFY_URL", "notifications", "ntfy_url", False),
    ("ASTRA_BRAIN_URL", "brain", "url", False),
    ("BRIEFING_FEED", "briefing", "nachrichten_feed", False),
]


def apply_env_overrides(data: dict[str, Any], environ: Any = None) -> list[str]:
    """Setzt Werte aus der Umgebung (.env) ein. Gibt die Namen der gesetzten Werte zurück."""
    environ = os.environ if environ is None else environ
    used = []
    for env, section, key, is_list in ENV_OVERRIDES:
        raw = str(environ.get(env, "") or "").strip()
        if not raw:
            continue
        value: Any = [v.strip() for v in raw.split(",") if v.strip()] if is_list else raw
        data.setdefault(section, {})
        if not isinstance(data[section], dict):
            data[section] = {}
        data[section][key] = value
        used.append(env)
    return used


# Passwort in der .env, aber Adresse fehlt -> deutlicher Hinweis beim Start (statt dass
# Kalender/Mail/Spotify einfach still verschwinden, z. B. nach dem Umzug in die .env)
_MISSING_HINTS = [
    ("NEXTCLOUD_APP_PASSWORD", "nextcloud", "url", "NEXTCLOUD_URL", "Nextcloud"),
    ("NEXTCLOUD_APP_PASSWORD", "nextcloud", "user", "NEXTCLOUD_USER", "Nextcloud"),
    ("MAIL_PASSWORD", "mail", "user", "MAIL_USER", "E-Mail"),
]


def missing_personal_values(data: dict[str, Any], environ: Any = None) -> list[str]:
    """Hinweise, wenn zu einem Passwort in der .env die Adresse/der Benutzer fehlt."""
    environ = os.environ if environ is None else environ
    out = []
    for secret, section, key, env, what in _MISSING_HINTS:
        if str(environ.get(secret, "") or "").strip() and not str((data.get(section) or {}).get(key) or "").strip():
            out.append(f"{what}: {env} fehlt – trag ihn in die .env ein (siehe .env.example), "
                       f"sonst ist {what} aus.")
    return list(dict.fromkeys(out))


def config_stamp(user_data: dict[str, Any]) -> str:
    """Kurze Prüfsumme über die Werte aus config.yaml (Kommentare zählen nicht). Damit erkennt
    ein neuer Start, dass die laufende ASTRA noch mit alten Einstellungen arbeitet."""
    text = json.dumps(user_data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def load_config(path: str | Path | None = None) -> Config:
    """Liest die Konfiguration und lädt die .env-Datei (falls vorhanden)."""
    try:
        from dotenv import load_dotenv

        load_dotenv(PROJECT_ROOT / ".env")
    except ImportError:  # python-dotenv ist optional
        pass

    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    user_data: dict[str, Any] = {}
    if config_path.exists():
        with open(config_path, encoding="utf-8") as fh:
            user_data = yaml.safe_load(fh) or {}
    data = _deep_merge(DEFAULTS, user_data)
    apply_env_overrides(data)
    for hint in missing_personal_values(data):
        print(f"[Einstellungen] {hint}", flush=True)
    config = Config(data)
    config.stamp = config_stamp(user_data)
    return config
