"""Shared fixtures for library tests."""

from __future__ import annotations

import pytest

from accounts.models import Role
from accounts.tests.conftest import verified_client  # noqa: F401  (reuse the MFA factory)
from core.models import Organization


@pytest.fixture
def org(db):
    return Organization.objects.create(
        name="Library Practice", default_timezone="Asia/Kolkata", currency="INR"
    )


@pytest.fixture
def owner(verified_client, org):
    return verified_client("boss", is_superuser=True, role=Role.OWNER)


@pytest.fixture
def practitioner(verified_client, org):
    """PRACTITIONER — the library is practitioner/owner territory."""
    return verified_client("doctor")


@pytest.fixture
def frontdesk(verified_client, org):
    return verified_client("frontdesk", role=Role.FRONT_DESK)


@pytest.fixture
def make_pdf():
    """A minimal syntactically-plausible PDF upload."""

    def _make(name="handout.pdf", content=b"%PDF-1.4\n%%EOF\n"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return SimpleUploadedFile(
            name, content, content_type="application/pdf"
        )

    return _make
