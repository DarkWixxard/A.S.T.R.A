"""Tests für die Minimal-Ansicht des HUD (nur der ASTRA-Kern, Schlafmodus, „zeig das HUD“)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from astra.config import load_config
from astra.interfaces.web import Hub, create_app


class _FakeBrain:
    def ask(self, text, on_text=None, on_status=None, confirm=None):
        return f"echo: {text}"

    def reset(self):
        pass


def _client(tmp_path, **web):
    cfg = load_config()
    cfg.data["memory"]["path"] = str(tmp_path / "memory.json")
    cfg.data["logging"]["path"] = str(tmp_path / "logs")
    cfg.data["web"].update(web)
    return TestClient(create_app(cfg, _FakeBrain, Hub()), base_url="http://127.0.0.1:8765")


def test_default_view_is_minimal_with_wake_word(tmp_path):
    cfg = _client(tmp_path).get("/api/config").json()
    assert cfg["view"] == "minimal"
    assert cfg["wake_on_start"] is True
    assert cfg["confirm"] == "sprache"


@pytest.mark.parametrize("value, expected", [
    ("sprache", "sprache"), ("Fenster", "fenster"), ("quatsch", "sprache"),
])
def test_confirm_setting(tmp_path, value, expected):
    assert _client(tmp_path, bestaetigung=value).get("/api/config").json()["confirm"] == expected


@pytest.mark.parametrize("value, expected", [
    ("voll", "voll"), ("Voll ", "voll"), ("minimal", "minimal"), ("quatsch", "minimal"),
])
def test_view_setting(tmp_path, value, expected):
    assert _client(tmp_path, ansicht=value).get("/api/config").json()["view"] == expected


def test_wake_on_start_can_be_turned_off(tmp_path):
    cfg = _client(tmp_path, aktivierungswort_beim_start=False).get("/api/config").json()
    assert cfg["wake_on_start"] is False


def test_page_has_subtitle_and_minimal_button(tmp_path):
    html = _client(tmp_path).get("/").text
    assert 'id="subtitle"' in html
    assert 'id="tb-minimal"' in html
