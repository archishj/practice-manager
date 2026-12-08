"""Money helpers — integer cents everywhere, no floats (plan §0).

INR is the default currency and displays with Indian digit grouping
(₹1,50,000.00); USD uses western grouping. Minor units only at the
boundaries: everything stored, summed and compared is an int.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

_CENTS = Decimal("100")
_SYMBOLS = {"USD": "$", "INR": "₹"}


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


def _group_indian(digits: str) -> str:
    """Indian digit grouping: last 3 digits, then groups of 2 (1,50,000)."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail])


def format_cents(cents: int, currency: str = "USD") -> str:
    """Render cents as a display string.

    USD: $1,299.99 (western grouping). INR: ₹1,29,999.00 (Indian grouping,
    plan §0). Server-side rendering (PDFs) uses this; the SPA has its own
    equivalent in apps/web/src/utils/money.ts.
    """
    symbol = _SYMBOLS.get(currency.upper(), f"{currency.upper()} ")
    sign = "-" if cents < 0 else ""
    cents = abs(int(cents))
    whole, frac = divmod(cents, 100)
    digits = f"{whole:,}" if currency.upper() != "INR" else _group_indian(str(whole))
    return f"{sign}{symbol}{digits}.{frac:02d}"
