"""Money helpers — integer cents everywhere, no floats (plan §0)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_CENTS = Decimal("100")
_SYMBOLS = {"USD": "$"}


def to_cents(amount: Decimal | str | int) -> int:
    """Convert a decimal amount to integer cents (half-up rounding)."""
    try:
        value = Decimal(str(amount))
    except InvalidOperation as exc:
        raise ValueError(f"invalid monetary amount: {amount!r}") from exc
    return int((value * _CENTS).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def from_cents(cents: int) -> Decimal:
    """Convert integer cents back to a Decimal amount."""
    return Decimal(cents) / _CENTS


def format_cents(cents: int, currency: str = "USD") -> str:
    """Render cents as a display string, e.g. 12999 -> '$129.99'."""
    symbol = _SYMBOLS.get(currency.upper(), f"{currency.upper()} ")
    sign = "-" if cents < 0 else ""
    cents = abs(int(cents))
    return f"{sign}{symbol}{cents // 100:,}.{cents % 100:02d}"
