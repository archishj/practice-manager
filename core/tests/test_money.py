"""Money helpers — cents everywhere."""

from decimal import Decimal

import pytest

from core.money import format_cents, from_cents, to_cents


def test_to_cents_exact():
    assert to_cents("129.99") == 12999
    assert to_cents(50) == 5000
    assert to_cents("0.05") == 5


def test_to_cents_rounds_half_up():
    assert to_cents("1.005") == 101
    assert to_cents("1.004") == 100


def test_to_cents_rejects_garbage():
    with pytest.raises(ValueError):
        to_cents("not-a-number")


def test_from_cents_roundtrip():
    assert from_cents(12999) == Decimal("129.99")
    assert to_cents(from_cents(12999)) == 12999


def test_format_cents():
    assert format_cents(12999) == "$129.99"
    assert format_cents(5) == "$0.05"
    assert format_cents(-2500) == "-$25.00"
    assert format_cents(123456789) == "$1,234,567.89"
