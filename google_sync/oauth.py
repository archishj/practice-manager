"""Google OAuth 2.0 — plain REST, no heavyweight client libraries.

Flow (plan §4 Phase 3.5): consent URL with state → callback exchanges the
code → refresh token stored encrypted (KeyProvider seam). access_type=offline
+ prompt=consent guarantees a refresh token.
"""

from __future__ import annotations

from urllib.parse import urlencode

import requests
from django.conf import settings as dj_settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",  # push appointments
    "https://www.googleapis.com/auth/calendar.readonly",  # freebusy overlay
    "https://www.googleapis.com/auth/userinfo.email",  # identify the account
]
TIMEOUT = 15


def is_configured() -> bool:
    return bool(dj_settings.GOOGLE_CLIENT_ID and dj_settings.GOOGLE_CLIENT_SECRET)


def build_auth_url(state: str) -> str:
    params = {
        "client_id": dj_settings.GOOGLE_CLIENT_ID,
        "redirect_uri": dj_settings.GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def exchange_code(code: str) -> dict:
    resp = requests.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": dj_settings.GOOGLE_CLIENT_ID,
            "client_secret": dj_settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": dj_settings.GOOGLE_REDIRECT_URI,
            "grant_type": "authorization_code",
        },
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()  # access_token, expires_in, refresh_token


def refresh_access_token(refresh_token: str) -> tuple[str, int]:
    resp = requests.post(
        TOKEN_URL,
        data={
            "client_id": dj_settings.GOOGLE_CLIENT_ID,
            "client_secret": dj_settings.GOOGLE_CLIENT_SECRET,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["access_token"], int(data.get("expires_in", 3600))


def fetch_user_email(access_token: str) -> str:
    resp = requests.get(
        USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()["email"]


def revoke_token(token: str) -> None:
    """Best-effort revoke at Google — the local connection is removed
    regardless of whether this succeeds."""
    try:
        requests.post(REVOKE_URL, data={"token": token}, timeout=TIMEOUT)
    except requests.RequestException:  # noqa: BLE001
        pass
