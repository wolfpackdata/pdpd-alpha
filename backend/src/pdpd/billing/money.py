"""The money type: **integer micro-USD**, never a float (spec 01 §15).

One millionth of a dollar is the unit every money column, every forecast and every ledger entry
carries. The reason is the §15 requirement itself — *"the bulk pre-flight estimate and the cap
forecast are the same numbers"* — which cannot survive binary floating point: ``0.005 * 3`` is not
``0.015`` in IEEE 754, so a forecast over 40,000 pages and a meter over the same 40,000 pages would
drift apart by cents that nobody could explain to a merchant.

Micro-USD (rather than cents) because the tier-3 meter is **$0.005 per PDP** — half a cent. Cents
could not represent the unit price at all, and a unit price that has to be rounded before it is
multiplied is a price the invoice cannot be reconciled against.

Formatting is display-only and lives here so there is one rounding rule: :func:`format_usd` rounds
half-up to the cent for presentation and never feeds anything back into the arithmetic.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

__all__ = ["MICROS_PER_USD", "format_usd", "usd_to_micros", "micros_to_usd_decimal"]

#: Micro-USD in one dollar. The scale factor of every money integer in pdpd.
MICROS_PER_USD = 1_000_000


def usd_to_micros(dollars: str | int | Decimal) -> int:
    """Exact dollars → micro-USD. Takes a string or :class:`~decimal.Decimal`, never a float.

    A float argument is refused rather than silently accepted: ``usd_to_micros(0.005)`` would
    already have lost the value before this function saw it, and a money conversion that starts
    from an approximation cannot be made exact afterwards.
    """
    if isinstance(dollars, float):  # pragma: no cover - guarded at the type level in callers
        raise TypeError("money is never a float — pass a str or Decimal")
    return int((Decimal(dollars) * MICROS_PER_USD).to_integral_value(rounding=ROUND_HALF_UP))


def micros_to_usd_decimal(micros: int) -> Decimal:
    """Micro-USD → an exact :class:`~decimal.Decimal` dollar amount (no rounding)."""
    return Decimal(micros) / Decimal(MICROS_PER_USD)


def format_usd(micros: int) -> str:
    """Display only: ``-1_234_500`` → ``"-$1.23"``. Never an input to further arithmetic."""
    value = micros_to_usd_decimal(abs(micros)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if micros < 0 else ""
    return f"{sign}${value}"
