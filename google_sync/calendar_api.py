"""Google Calendar API calls — plain REST via requests (plan §4 Phase 3.5).

Every call carries a short timeout; the caller (services.push_appointment)
treats any failure as non-fatal — bookings never fail because Google is
slow or down; the nightly reconciliation sweep heals drift.
"""

from __future__ import annotations

import requests

EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events"
FREEBUSY_URL = "https://www.googleapis.com/calendar/v3/freeBusy"
TIMEOUT = 15


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def insert_event(calendar_id: str, token: str, body: dict) -> str:
    url = EVENTS_URL.format(calendar_id=calendar_id)
    resp = requests.post(url, headers=_headers(token), json=body, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()["id"]


def update_event(calendar_id: str, token: str, event_id: str, body: dict) -> bool:
    """Full update; returns False when the event vanished from Google
    (deleted in their UI) so the caller can re-create it."""
    url = f"{EVENTS_URL.format(calendar_id=calendar_id)}/{event_id}"
    resp = requests.put(url, headers=_headers(token), json=body, timeout=TIMEOUT)
    if resp.status_code == 404:
        return False
    resp.raise_for_status()
    return True


def delete_event(calendar_id: str, token: str, event_id: str) -> bool:
    url = f"{EVENTS_URL.format(calendar_id=calendar_id)}/{event_id}"
    resp = requests.delete(url, headers=_headers(token), timeout=TIMEOUT)
    if resp.status_code == 404:
        return False
    resp.raise_for_status()
    return True


def fetch_busy(calendar_id: str, token: str, time_min: str, time_max: str) -> list[dict]:
    """Freebusy intervals — times only, never event titles or details
    (privacy-preserving by API design)."""
    resp = requests.post(
        FREEBUSY_URL,
        headers=_headers(token),
        json={
            "timeMin": time_min,
            "timeMax": time_max,
            "items": [{"id": calendar_id}],
        },
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    calendars = resp.json().get("calendars", {})
    return calendars.get(calendar_id, {}).get("busy", [])
