"""Google Calendar API endpoints (Phase 3.5).

- status/connect/disconnect/settings: DRF, schedule.manage permission
  (configuring integrations is an owner-level action)
- callback: a PLAIN Django view — the OAuth redirect lands here with the
  user's app session (state token protects against CSRF)
- busy: schedule.view — the overlay shown while booking
"""

from __future__ import annotations

import secrets

from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.policy import MethodActionPermission
from audit.models import Action
from audit.services import audit

from . import calendar_api, oauth
from .models import GoogleConnection

STATE_SESSION_KEY = "google_oauth_state"


class StatusView(APIView):
    required_actions = {"GET": ("schedule.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        connection = GoogleConnection.objects.first()
        calendar_url = None
        if connection is not None:
            calendar_url = (
                f"https://calendar.google.com/calendar/r?cid={connection.calendar_id}"
                if connection.calendar_id != "primary"
                else "https://calendar.google.com/calendar/r"
            )
        return Response(
            {
                "configured": oauth.is_configured(),
                "connected": connection is not None,
                "email": connection.google_email if connection else None,
                "calendar_id": connection.calendar_id if connection else None,
                "use_initials": connection.use_initials if connection else False,
                "last_synced_at": connection.last_synced_at if connection else None,
                "calendar_url": calendar_url,
            }
        )


class ConnectView(APIView):
    """Returns the Google consent URL; the SPA then full-page redirects."""

    required_actions = {"POST": ("schedule.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request):
        if not oauth.is_configured():
            return Response(
                {
                    "detail": "Google OAuth isn't configured yet — set GOOGLE_CLIENT_ID "
                    "and GOOGLE_CLIENT_SECRET in .env (see README)."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        state = secrets.token_urlsafe(32)
        request.session[STATE_SESSION_KEY] = state
        return Response({"auth_url": oauth.build_auth_url(state)})


class CallbackView(APIView):
    """OAuth redirect target. Validate state, exchange the code, store the
    connection with encrypted tokens, land back in the SPA.

    Deliberately AllowAny + exempt from the MFA gate (see accounts.middleware):
    the Google consent round-trip can outlast the session idle timeout — the
    one-time `state` token is the CSRF protection here, and solo practice
    means any active staff user owns the connection anyway."""

    permission_classes = [AllowAny]

    def get(self, request):
        redirect = HttpResponseRedirect("/settings?google=")
        if not oauth.is_configured():
            redirect["Location"] = "/settings?google=error"
            return redirect

        expected_state = request.session.pop(STATE_SESSION_KEY, None)
        code = request.GET.get("code", "")
        if not expected_state or request.GET.get("state", "") != expected_state or not code:
            redirect["Location"] = "/settings?google=error"
            return redirect

        try:
            tokens = oauth.exchange_code(code)
            refresh_token = tokens.get("refresh_token")
            access_token = tokens["access_token"]
            if not refresh_token:
                redirect["Location"] = "/settings?google=no-refresh-token"
                return redirect
            email = oauth.fetch_user_email(access_token)
        except Exception as exc:  # noqa: BLE001 — land in the SPA with an error, not a 500
            import logging

            logging.getLogger(__name__).exception(
                "Google callback failed: %s | code=%s...", type(exc).__name__, code[:20]
            )
            redirect["Location"] = "/settings?google=error"
            return redirect

        owner_id = (
            request.user.pk
            if request.user.is_authenticated
            else self._first_staff_id()
        )
        if owner_id is None:  # no staff at all (practically impossible)
            redirect["Location"] = "/settings?google=error"
            return redirect

        connection, _ = GoogleConnection.objects.update_or_create(
            user_id=owner_id,
            defaults={"google_email": email, "calendar_id": "primary"},
        )
        connection.set_tokens(
            refresh_token, access_token, int(tokens.get("expires_in", 3600))
        )
        connection.save()

        actor = request.user if request.user.is_authenticated else None
        audit(
            Action.GOOGLE_CONNECTED,
            request=request,
            actor=actor,
            org=None,
            entity_type="google_connection",
            entity_id=connection.pk,
        )
        redirect["Location"] = "/settings?google=connected"
        return redirect

    def _first_staff_id(self) -> int | None:
        """The practice's first active staff user (solo practice: the owner)."""
        from django.contrib.auth import get_user_model

        owner = get_user_model().objects.filter(is_active=True).order_by("pk").first()
        return owner.pk if owner else None



class DisconnectView(APIView):
    required_actions = {"POST": ("schedule.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request):
        connection = GoogleConnection.objects.first()
        if connection is None:
            return Response({"detail": "Not connected."}, status=400)
        try:
            oauth.revoke_token(connection.refresh_token)
        except Exception:  # noqa: BLE001 — local removal happens regardless
            pass
        email = connection.google_email
        connection.delete()
        audit(
            Action.GOOGLE_DISCONNECTED,
            request=request,
            actor=request.user,
            entity_type="google_connection",
            entity_id=email,
        )
        # leave mirrored events where they are — Google is now just a copy
        return Response(status=status.HTTP_204_NO_CONTENT)


class SettingsView(APIView):
    """Toggle the initials-only mode (DPDP choice) and target calendar."""

    required_actions = {"POST": ("schedule.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request):
        connection = get_object_or_404(GoogleConnection, user=request.user)
        use_initials = request.data.get("use_initials")
        calendar_id = request.data.get("calendar_id")
        update_fields = []
        if isinstance(use_initials, bool):
            connection.use_initials = use_initials
            update_fields.append("use_initials")
        if calendar_id:
            connection.calendar_id = str(calendar_id)[:255]
            update_fields.append("calendar_id")
        if update_fields:
            connection.save(update_fields=update_fields)
        return Response(
            {
                "use_initials": connection.use_initials,
                "calendar_id": connection.calendar_id,
            }
        )


class BusyView(APIView):
    """The overlay: Google busy intervals for a range — times only, never
    titles. Soft guidance while booking; never a hard block.

    Malformed windows get a 400 (visible in dev tools) rather than being
    forwarded to Google, which would reject them and look like an empty
    calendar. Genuine Google-side failures still degrade to [] — the overlay
    never blocks the app because Google is slow or down."""

    required_actions = {"GET": ("schedule.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        connection = GoogleConnection.objects.first()
        if connection is None:
            return Response([])
        start = request.query_params.get("start")
        end = request.query_params.get("end")
        if (
            not start
            or not end
            or parse_datetime(start) is None
            or parse_datetime(end) is None
        ):
            return Response(
                {"detail": "start and end must be ISO-8601 timestamps "
                 "(encode '+' offsets as %2B)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            token = connection.get_access_token()
            busy = calendar_api.fetch_busy(
                connection.calendar_id, token, start, end
            )
            return Response(busy)
        except Exception:  # noqa: BLE001 — overlay degrades to empty, never blocks
            return Response([])
