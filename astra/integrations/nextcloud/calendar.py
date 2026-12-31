"""Kalender und Aufgaben aus Nextcloud (CalDAV) – nur lesen.

Wiederkehrende Termine und Ausnahmen (z. B. eine ausgelassene Woche) rechnet
``recurring-ical-events`` aus; Zeiten werden in die Ortszeit umgerechnet, ganztägige
Termine (Feiertage) bleiben ganztägig.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .dav import DavClient

CAL_PROPS = "<d:displayname/><d:resourcetype/><c:supported-calendar-component-set/><cs:getctag/>"


def list_calendars(client: DavClient) -> list[dict[str, Any]]:
    out = []
    for r in client.propfind(f"/remote.php/dav/calendars/{client.user}/", CAL_PROPS):
        rtype = r.props.get("resourcetype") or []
        # Abonnements (z. B. Google-Kalender per iCal-Link) sind lesbar, aber schreibgeschützt
        if "calendar" not in rtype and "subscribed" not in rtype:
            continue
        comps = r.props.get("supported-calendar-component-set") or []
        out.append({"href": r.href, "name": r.props.get("displayname") or r.href.rstrip("/").rsplit("/", 1)[-1],
                    "events": "VEVENT" in comps or not comps, "tasks": "VTODO" in comps,
                    "read_only": "subscribed" in rtype})
    return out


def _query(component: str, start: datetime | None = None, end: datetime | None = None) -> str:
    rng = ""
    if start and end:
        fmt = "%Y%m%dT%H%M%SZ"
        rng = (f'<c:time-range start="{start.astimezone(ZoneInfo("UTC")).strftime(fmt)}" '
               f'end="{end.astimezone(ZoneInfo("UTC")).strftime(fmt)}"/>')
    return ('<?xml version="1.0"?><c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
            '<d:prop><d:getetag/><c:calendar-data/></d:prop><c:filter><c:comp-filter name="VCALENDAR">'
            f'<c:comp-filter name="{component}">{rng}</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>')


# Abonnierte Kalender liefert Nextcloud nur aus ihrem Zwischenspeicher, und nur, wenn man
# ausdrücklich danach fragt (so macht es auch die Kalender-App von Nextcloud selbst).
SUBSCRIPTION_HEADERS = {"X-NC-CalDAV-Webcal-Caching": "On"}


def fetch_ics(client: DavClient, href: str, component: str, start=None, end=None,
              subscribed: bool = False) -> list[str]:
    found = client.report(href, _query(component, start, end), headers=SUBSCRIPTION_HEADERS if subscribed else None)
    return [r.props.get("calendar-data", "") for r in found
            if r.props.get("calendar-data")]


def _to_local(value: Any, tz: ZoneInfo) -> tuple[datetime, bool]:
    """(Zeitpunkt in Ortszeit, ganztägig?)"""
    if isinstance(value, datetime):
        if value.tzinfo is None:  # "floating" Zeit = Ortszeit
            return value.replace(tzinfo=tz), False
        return value.astimezone(tz), False
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=tz), True
    raise ValueError(f"unbekannter Zeitwert {value!r}")


def expand_events(ics_list: list[str], start: datetime, end: datetime, tz: ZoneInfo,
                  calendar: str = "") -> list[dict[str, Any]]:
    import icalendar
    import recurring_ical_events

    events = []
    for ics in ics_list:
        cal = icalendar.Calendar.from_ical(ics)
        for ev in recurring_ical_events.of(cal).between(start, end):
            begin, all_day = _to_local(ev.get("DTSTART").dt, tz)
            dtend = ev.get("DTEND")
            if dtend is not None:
                finish, _ = _to_local(dtend.dt, tz)
            elif ev.get("DURATION") is not None:
                finish = begin + ev.get("DURATION").dt
            else:
                finish = begin + (timedelta(days=1) if all_day else timedelta(0))
            item = {
                "titel": str(ev.get("SUMMARY", "(ohne Titel)")),
                "ganztaegig": all_day,
                "beginn": begin.strftime("%d.%m.%Y") if all_day else begin.strftime("%d.%m.%Y %H:%M"),
                "ende": (finish - timedelta(days=1)).strftime("%d.%m.%Y") if all_day else finish.strftime("%H:%M"),
                "wochentag": ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"][begin.weekday()],
                "kalender": calendar,
                "_start": begin.isoformat(),
                "id": str(ev.get("UID", "")),
                "_uid": str(ev.get("UID", "")),
            }
            if ev.get("LOCATION"):
                item["ort"] = str(ev.get("LOCATION"))
            events.append(item)
    events.sort(key=lambda e: e["_start"])
    return events


def parse_tasks(ics_list: list[str], tz: ZoneInfo, calendar: str = "") -> list[dict[str, Any]]:
    import icalendar

    tasks = []
    for ics in ics_list:
        cal = icalendar.Calendar.from_ical(ics)
        for todo in cal.walk("VTODO"):
            status = str(todo.get("STATUS", "NEEDS-ACTION")).upper()
            item: dict[str, Any] = {
                "titel": str(todo.get("SUMMARY", "(ohne Titel)")),
                "erledigt": status == "COMPLETED" or todo.get("COMPLETED") is not None,
                "liste": calendar,
                "id": str(todo.get("UID", "")),
                "_uid": str(todo.get("UID", "")),
            }
            due = todo.get("DUE")
            if due is not None:
                when, all_day = _to_local(due.dt, tz)
                item["faellig"] = when.strftime("%d.%m.%Y") if all_day else when.strftime("%d.%m.%Y %H:%M")
                item["_due"] = when.isoformat()
            if todo.get("PRIORITY") not in (None, 0):
                item["prioritaet"] = int(todo.get("PRIORITY"))
            tasks.append(item)
    tasks.sort(key=lambda t: (t["erledigt"], t.get("_due", "9999")))
    return tasks
