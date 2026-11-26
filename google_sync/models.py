"""Google Calendar connection (Phase 3.5) — one account, one connection.

Tokens are encrypted at rest with the same KeyProvider seam as session
notes (plan §3): a raw DB dump yields ciphertext plus an opaque key ref.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone as dj_timezone

from core.crypto_fields import decrypt_value, encrypt_value

from . import oauth


class GoogleConnection(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="google_connection",
    )
    google_email = models.EmailField()
    calendar_id = models.CharField(max_length=255, default="primary")
    token_key_ref = models.CharField(max_length=128)
    refresh_token_ct = models.BinaryField()
    access_token_ct = models.BinaryField(null=True, blank=True)
    access_token_expires_at = models.DateTimeField(null=True, blank=True)
    use_initials = models.BooleanField(
        default=False,
        help_text="Show client initials instead of full names in Google events",
    )
    connected_at = models.DateTimeField(auto_now_add=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.google_email} → {self.calendar_id}"

    # ---- token handling (encrypted at rest) ------------------------------ #

    def set_tokens(self, refresh_token: str, access_token: str, expires_in: int) -> None:
        self.refresh_token_ct, self.token_key_ref = encrypt_value(refresh_token)
        self.set_access_token(access_token, expires_in)

    def set_access_token(self, access_token: str, expires_in: int) -> None:
        if not access_token:
            self.access_token_ct = None
            self.access_token_expires_at = None
            return
        self.access_token_ct, _ = encrypt_value(access_token, key_ref=self.token_key_ref)
        self.access_token_expires_at = dj_timezone.now() + timedelta(
            seconds=expires_in or 3600
        )

    @property
    def refresh_token(self) -> str:
        return decrypt_value(self.refresh_token_ct, self.token_key_ref)

    def get_access_token(self) -> str:
        """Cached access token; transparently refreshes when expired."""
        if self.access_token_ct:
            expires_at = self.access_token_expires_at or dj_timezone.now()
            if expires_at > dj_timezone.now() + timedelta(seconds=60):
                return decrypt_value(self.access_token_ct, self.token_key_ref)
        token, expires_in = oauth.refresh_access_token(self.refresh_token)
        self.set_access_token(token, expires_in)
        self.save(update_fields=["access_token_ct", "access_token_expires_at"])
        return token
