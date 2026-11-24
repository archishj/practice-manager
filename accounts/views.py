"""Auth endpoints: login (with TOTP bootstrap), MFA verify, logout, me, csrf.

Login flow (plan §3): password first, then TOTP.
- A user WITH a confirmed TOTP device gets {"mfa_required": true} and must
  verify before any other API call is allowed.
- A user with NO device yet is put through enrollment: the response carries
  the otpauth provisioning URI + secret so the SPA can show a QR. Fine on
  localhost; always behind TLS in any real deployment.
"""

from __future__ import annotations

import base64
import secrets
import time
from urllib.parse import quote

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from django_otp import login as otp_login
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import Action
from audit.services import audit

from .policy import ActionPermission, get_staff_profile
from .serializers import LoginSerializer, MfaVerifySerializer, StaffSerializer


def _totp_devices(user, confirmed: bool):
    return TOTPDevice.objects.filter(user=user, confirmed=confirmed).order_by("id")


class CsrfView(APIView):
    """Sets the csrftoken cookie so the SPA can POST safely.

    DRF's SessionAuthentication enforces CSRF for authenticated unsafe
    methods (e.g. MFA verify, logout) — this is how the SPA gets its token.
    """

    permission_classes = [AllowAny]

    @method_decorator(ensure_csrf_cookie)
    def get(self, request):
        return Response({"detail": "CSRF cookie set"})


class LoginView(APIView):
    """Password step. Success logs the user in but does NOT satisfy MFA —
    the VerifiedApiMiddleware blocks all other /api/ calls until they verify."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # authenticate() emits user_login_failed itself on bad credentials,
        # which the audit receivers pick up.
        user = authenticate(
            request,
            username=serializer.validated_data["username"],
            password=serializer.validated_data["password"],
        )
        if user is None or not user.is_active:
            return Response({"detail": "Invalid credentials."}, status=status.HTTP_401_UNAUTHORIZED)

        auth_login(request, user)  # cycles the session key; audited via signal

        # Session policy anchors (checked by SessionTimeoutMiddleware)
        request.session["issued_at"] = time.time()
        request.session["last_activity"] = time.time()

        if _totp_devices(user, confirmed=True).exists():
            return Response({"mfa_required": True})

        # First login: bootstrap enrollment. Reuse any pending unconfirmed device.
        device = _totp_devices(user, confirmed=False).first()
        if device is None:
            device = TOTPDevice.objects.create(
                user=user, name="default", key=secrets.token_hex(20), confirmed=False
            )
        secret_b32 = base64.b32encode(bytes.fromhex(device.key)).decode()
        label = quote(f"Practice Manager:{user.username}")
        otpauth_url = (
            f"otpauth://totp/{label}?secret={secret_b32}"
            f"&issuer={quote('Practice Manager')}"
            f"&digits={device.digits}&period={device.step}"
        )
        return Response(
            {
                "enrollment_required": True,
                "secret": secret_b32,
                "otpauth_url": otpauth_url,
            }
        )


class MfaVerifyView(APIView):
    """TOTP step. Confirms pending devices (enrollment) and marks the session
    as MFA-verified via django_otp.login()."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = MfaVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data["token"]
        user = request.user

        # 1) an already-confirmed device
        for device in _totp_devices(user, confirmed=True):
            if device.verify_token(token):
                otp_login(request, device)
                audit(
                    Action.MFA_VERIFIED,
                    request=request,
                    actor=user,
                    entity_type="auth",
                    entity_id="mfa",
                )
                return Response({"verified": True})

        # 2) a pending enrollment device — confirm it on success
        for device in _totp_devices(user, confirmed=False):
            if device.verify_token(token):
                device.confirmed = True
                device.save()
                otp_login(request, device)
                audit(
                    Action.MFA_ENROLLED,
                    request=request,
                    actor=user,
                    entity_type="auth",
                    entity_id="mfa",
                )
                return Response({"verified": True, "enrolled": True})

        audit(
            Action.MFA_VERIFY_FAILED,
            request=request,
            actor=user,
            entity_type="auth",
            entity_id="mfa",
        )
        return Response({"detail": "Invalid or expired token."}, status=status.HTTP_403_FORBIDDEN)


class LogoutView(APIView):
    permission_classes = [AllowAny]  # safe no-op when already logged out

    def post(self, request):
        auth_logout(request)  # audited via signal
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    """Who am I? Reachable while MFA is pending (middleware exempts /api/auth/)
    so the SPA can resume at the token step after a page refresh."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        profile = get_staff_profile(request.user)
        return Response(
            {
                "username": request.user.username,
                "first_name": request.user.first_name,
                "last_name": request.user.last_name,
                "role": profile.role if profile else None,
                "timezone": profile.timezone if profile else "UTC",
                "has_mfa": _totp_devices(request.user, confirmed=True).exists(),
                "is_verified": bool(request.user.is_verified()),
            }
        )


class StaffListView(APIView):
    """Owner/admin-only listing of staff accounts (matrix: 'manage users')."""

    permission_classes = [ActionPermission]
    required_action = "staff.view"

    def get(self, request):
        User = get_user_model()
        users = (
            User.objects.filter(is_active=True)
            .select_related("staff_profile")
            .order_by("username")
        )
        return Response([StaffSerializer(u).data for u in users])
