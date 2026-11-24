"""seed_demo — must be idempotent and produce only synthetic data."""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from core.models import Organization


@pytest.mark.django_db
def test_seed_demo_is_idempotent():
    call_command("seed_demo", verbosity=0)
    call_command("seed_demo", verbosity=0)

    assert Organization.objects.count() == 1
    owner = get_user_model().objects.get(username="owner")
    assert owner.is_superuser and owner.is_staff
    assert owner.email == "owner@practice.test"
