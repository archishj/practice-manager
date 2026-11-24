"""RBAC policy engine (plan §3 gate: 'forbidden endpoint -> 403')."""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model

from accounts.models import Role
from accounts.policy import can
from accounts.tests.conftest import make_owner

User = get_user_model()


def test_anonymous_has_no_permissions():
    assert can(None, "schedule.view") is False


def test_user_without_profile_has_no_permissions(db):
    user = make_owner("orphan")
    user.staff_profile.delete()
    # Deleting a reverse one-to-one leaves the object cached on THIS instance;
    # a fresh request loads the user anew — simulate exactly that.
    fresh = User.objects.get(pk=user.pk)
    assert can(fresh, "schedule.view") is False


def test_matrix_spot_checks(db):
    owner = make_owner("owner1")
    assert can(owner, "staff.view") is True
    assert can(owner, "anything.at.all") is True  # "*"

    practitioner = User.objects.create_user(username="doc", password="pw-12345678")
    practitioner.staff_profile.role = Role.PRACTITIONER
    practitioner.staff_profile.save()
    assert can(practitioner, "notes.sign") is True
    assert can(practitioner, "billing.manage") is False
    assert can(practitioner, "staff.view") is False

    bookkeeper = User.objects.create_user(username="books", password="pw-12345678")
    bookkeeper.staff_profile.role = Role.BILLING
    bookkeeper.staff_profile.save()
    assert can(bookkeeper, "billing.manage") is True
    assert can(bookkeeper, "notes.view") is False


@pytest.mark.django_db
def test_owner_lists_staff_but_billing_role_gets_403(verified_client):
    owner_client, _ = verified_client("owner", is_superuser=True)
    billing_client, _ = verified_client("bookkeeper", role=Role.BILLING)

    assert owner_client.get("/api/staff/").status_code == 200
    assert billing_client.get("/api/staff/").status_code == 403
