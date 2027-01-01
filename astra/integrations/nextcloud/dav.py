"""Kleiner WebDAV/CalDAV-Client für Nextcloud – nur Standardbibliothek.

- Nur HTTPS, das Zertifikat wird immer geprüft (eigene CA im Heimnetz über ``ca_file``).
  ``allow_http`` gibt es nur für Tests und ausdrücklich lokale Testserver.
- Anmeldung mit Benutzername und **App-Passwort**. Das Passwort steht nur im
  Authorization-Header und taucht in keiner Fehlermeldung und keinem Log auf.
"""

from __future__ import annotations

import base64
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

NS = {"d": "DAV:", "c": "urn:ietf:params:xml:ns:caldav", "oc": "http://owncloud.org/ns",
      "nc": "http://nextcloud.org/ns", "cs": "http://calendarserver.org/ns/"}


class NextcloudError(RuntimeError):
    """Verständlicher Fehler ohne Zugangsdaten."""


class NextcloudAuthError(NextcloudError):
    """Benutzer oder App-Passwort stimmen nicht (401)."""


class NextcloudUnreachable(NextcloudError):
    """Keine Verbindung zum Server (Netz, Zertifikat) – betrifft alles, nicht nur einen Eintrag."""


class NextcloudConflict(NextcloudError):
    """Der Eintrag wurde inzwischen woanders geändert (ETag passt nicht) oder existiert schon."""


@dataclass
class DavResponse:
    href: str
    props: dict[str, Any] = field(default_factory=dict)
    status: str = ""


class DavClient:
    def __init__(self, url: str, user: str, password: str, ca_file: str = "", allow_http: bool = False,
                 timeout: float = 20) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" and not allow_http:
            raise NextcloudError("Nextcloud nur über HTTPS (nextcloud.url mit https:// angeben).")
        # Häufig wird die Adresse aus der Browserzeile kopiert („…/index.php/apps/calendar“
        # oder „…/remote.php/dav“). Gemeint ist immer die Nextcloud selbst -> Rest abschneiden.
        path = parts.path
        for marker in ("/index.php", "/remote.php", "/apps/", "/login"):
            if marker in path:
                path = path[: path.index(marker)]
        self.base = urllib.parse.urlunsplit((parts.scheme, parts.netloc, path.rstrip("/"), "", ""))
        self._origin = urllib.parse.urlunsplit((parts.scheme, parts.netloc, "", "", ""))
        self._prefix = path.rstrip("/")            # z. B. "/nextcloud", wenn sie in einem Unterordner liegt
        self.user = user
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self.timeout = timeout
        self._ctx = ssl.create_default_context(cafile=ca_file or None) if parts.scheme == "https" else None

    # ------------------------------------------------------------------ HTTP
    def request(self, method: str, path: str, body: bytes | None = None,
                headers: dict[str, str] | None = None) -> tuple[int, bytes, dict[str, str]]:
        url = self.url_for(path)
        if not url.startswith(self.base):
            raise NextcloudError("Adresse außerhalb der Nextcloud abgelehnt.")
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Authorization", self._auth)
        req.add_header("OCS-APIRequest", "true")
        req.add_header("Accept", "application/json, application/xml;q=0.9, */*;q=0.5")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise NextcloudAuthError(
                    f"Nextcloud lehnt die Anmeldung als Benutzer „{self.user}“ ab – App-Passwort prüfen "
                    "(NEXTCLOUD_APP_PASSWORD in der .env). Es muss im Konto genau dieses Benutzers erstellt "
                    "sein (NEXTCLOUD_USER). Wurde die .env gerade geändert: ASTRA neu starten, sie wird nur "
                    "beim Start gelesen.") from None
            if exc.code == 412:
                raise NextcloudConflict("Der Eintrag wurde inzwischen geändert (z. B. auf dem Handy) oder "
                                        "existiert schon – bitte neu laden und erneut fragen.") from None
            if exc.code == 403:
                raise NextcloudError("Keine Berechtigung (schreibgeschützt oder nicht freigegeben).") from None
            if exc.code == 404:
                raise NextcloudError("Nicht gefunden (oder für den Benutzer nicht freigegeben).") from None
            if exc.code == 405:
                raise NextcloudError(
                    f"Nextcloud meldet Fehler 405 (bei {method}): Diese Art Anfrage ist an der Adresse nicht "
                    "erlaubt. Meist stimmt NEXTCLOUD_URL nicht ganz (nur die Startadresse der Nextcloud, z. B. "
                    "https://cloud.example.de oder https://example.de/nextcloud) oder ein Proxy/Hoster sperrt "
                    "WebDAV-Anfragen wie REPORT.") from None
            raise NextcloudError(f"Nextcloud meldet Fehler {exc.code} (bei {method}).") from None
        except ssl.SSLError as exc:
            raise NextcloudUnreachable(f"Zertifikat der Nextcloud wird nicht vertraut ({exc.reason}). "
                                       "Eigene CA in nextcloud.ca_file eintragen – die Prüfung bleibt an.") from None
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise NextcloudUnreachable(f"Nextcloud nicht erreichbar ({reason}).") from None

    def url_for(self, path: str) -> str:
        """Pfad -> volle Adresse. Adressen aus Server-Antworten (href) beginnen schon mit dem
        Unterordner der Nextcloud („/nextcloud/remote.php/…“) und dürfen ihn nicht doppelt
        bekommen – sonst antwortet der Server z. B. mit Fehler 405 auf REPORT."""
        if path.startswith("http"):
            return path
        if self._prefix and (path == self._prefix or path.startswith(self._prefix + "/")):
            return self._origin + path
        return self.base + path

    def get_json(self, path: str) -> Any:
        _status, body, _h = self.request("GET", path)
        return json.loads(body or b"null")

    def get(self, path: str) -> bytes:
        return self.request("GET", path)[1]

    def propfind(self, path: str, props: str, depth: int = 1) -> list[DavResponse]:
        body = f'<?xml version="1.0"?><d:propfind {_xmlns()}><d:prop>{props}</d:prop></d:propfind>'
        _s, data, _h = self.request("PROPFIND", path, body.encode(), {"Depth": str(depth),
                                                                     "Content-Type": "application/xml"})
        return parse_multistatus(data)

    def report(self, path: str, body: str, depth: int = 1,
               headers: dict[str, str] | None = None) -> list[DavResponse]:
        _s, data, _h = self.request("REPORT", path, body.encode(), {
            "Depth": str(depth), "Content-Type": "application/xml", **(headers or {})})
        return parse_multistatus(data)

    def search(self, path: str, body: str) -> list[DavResponse]:
        _s, data, _h = self.request("SEARCH", path, body.encode(), {"Content-Type": "text/xml"})
        return parse_multistatus(data)


def _xmlns() -> str:
    return " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())


def parse_multistatus(data: bytes) -> list[DavResponse]:
    root = ET.fromstring(data)
    out = []
    for resp in root.findall("d:response", NS):
        href = urllib.parse.unquote(resp.findtext("d:href", default="", namespaces=NS))
        item = DavResponse(href=href)
        for propstat in resp.findall("d:propstat", NS):
            status = propstat.findtext("d:status", default="", namespaces=NS)
            if " 200 " not in status:
                continue
            item.status = status
            prop = propstat.find("d:prop", NS)
            for child in list(prop) if prop is not None else []:
                tag = child.tag.split("}", 1)[-1]
                if len(child):
                    item.props[tag] = [c.tag.split("}", 1)[-1] if not c.get("name") else c.get("name")
                                       for c in child]
                else:
                    item.props[tag] = child.text or ""
        out.append(item)
    return out
