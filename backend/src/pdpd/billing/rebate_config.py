"""The rebate + pre-buy-bundle ladders — **empty by default, set by Ry, never invented**.

Spec 01 §15 states two ladders and marks **both** an explicit placeholder:

* the **monthly usage rebate** paid in credits (*"⚠️ placeholder ladder"*), and
* the **pre-buy bundle discount** — *"larger bundles deeper"* (*"⚠️ placeholder"*), on top of the
  one **ruled** number here, the 25%-off floor (planning 05 §4).

A placeholder rate is not a number pdpd may state. So this module invents none: it carries the
*mechanism* and reads the *numbers* from a Ry-editable file at ``<data-dir>/config/billing.json``
(the same seam as :mod:`pdpd.auth.config`'s ``auth.json`` — per-instance, under the data-dir seam
of spec 07). The **code default is an empty rebate ladder and no bundle rungs above the floor**:
until Ry writes real numbers, pdpd computes no rebate and quotes no bundle deeper than the ruled
floor, and no surface renders a rate pdpd was never told.

**Why a file and not a table.** These are policy knobs, not tenant data: one instance-wide answer
to *"what does spend earn back"*, edited by the operator, exactly like the anti-abuse guardrails
(spec 01 §19: *"editable by Ry via config file or admin interface"*). A per-store column would be a
number every store carried a copy of, and the placeholder would have been baked into a default.

**Rates are basis points** — integers, so every rebate and every discounted price is exact integer
arithmetic (``micros * bps // 10_000``), never a ``* 0.075`` that rounds where no one is looking.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pdpd.billing import pricing
from pdpd.config import InstanceConfig

BILLING_CONFIG_FILE = "billing.json"

#: One basis point is 1/10,000. Read from :mod:`pdpd.billing.pricing` so the ladders and the
#: money arithmetic share one divisor rather than each carrying a copy.
BPS_DIVISOR = pricing.BPS_DIVISOR

#: The **ruled** pre-buy floor as basis points: 25% off is the floor (planning 05 §4). This is a
#: decided number, not a placeholder — it is the discount every pre-buy gets when Ry has configured
#: no deeper bundle rung, and it is exactly M6's :data:`pdpd.billing.pricing.PRE_BUY_DISCOUNT_*`.
PREBUY_FLOOR_DISCOUNT_BPS = (
    (pricing.PRE_BUY_DISCOUNT_DENOMINATOR - pricing.PRE_BUY_DISCOUNT_NUMERATOR)
    * BPS_DIVISOR
    // pricing.PRE_BUY_DISCOUNT_DENOMINATOR
)


@dataclass(frozen=True, order=True)
class Rung:
    """One rung of a ladder: *at or above this monthly spend, this rate applies*.

    ``order=True`` with ``min_spend_micros`` first so a list of rungs sorts by threshold — the
    applicable rung is the highest whose threshold the spend has reached.
    """

    min_spend_micros: int
    rate_bps: int


@dataclass(frozen=True)
class BillingLadders:
    """The resolved ladders for one instance. **Empty ``usage_rebate`` means no rebate program.**

    Both lists are ascending by ``min_spend_micros`` and hold only valid rungs (a malformed rung in
    the file is dropped, never guessed at). ``prebuy_bundles`` rungs above the floor are the only
    thing that makes a larger bundle cheaper than the ruled 25%; with none configured every bundle
    is quoted at the floor.
    """

    usage_rebate: tuple[Rung, ...] = field(default_factory=tuple)
    prebuy_bundles: tuple[Rung, ...] = field(default_factory=tuple)

    @property
    def rebate_configured(self) -> bool:
        """Whether Ry has set a usage-rebate ladder at all.

        The honesty gate for every rebate surface: when this is ``False`` there is **no rate to
        render**, and a client must say *"no rebate program is configured"* rather than show the
        spec's placeholder as though it were a price (D-023, spec 01 §15).
        """
        return bool(self.usage_rebate)


def _valid_rung(raw: object) -> Rung | None:
    """A rung is ``{min_spend_micros: int >= 0, rate_bps: int in [0, 10000]}`` or it is nothing.

    Dropping an invalid rung rather than defaulting it keeps pdpd from inventing a threshold or a
    rate the operator did not write — a malformed ladder computes *less*, never a number nobody set.
    """
    if not isinstance(raw, dict):
        return None
    threshold = raw.get("min_spend_micros")
    rate = raw.get("rate_bps")
    if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold < 0:
        return None
    if not isinstance(rate, int) or isinstance(rate, bool) or not (0 <= rate <= BPS_DIVISOR):
        return None
    return Rung(min_spend_micros=threshold, rate_bps=rate)


def _rungs(raw: object) -> tuple[Rung, ...]:
    if not isinstance(raw, list):
        return ()
    valid = [r for r in (_valid_rung(item) for item in raw) if r is not None]
    return tuple(sorted(valid))


def load_billing_ladders(config: InstanceConfig) -> BillingLadders:
    """Read ``<data-dir>/config/billing.json`` over the empty-by-default ladders.

    A missing, unreadable, or non-object file yields the code defaults: **no rebate program, no
    bundle rung above the floor**. Only the two known keys are read; anything else is ignored.
    """
    path = config.config_dir / BILLING_CONFIG_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return BillingLadders()
    if not isinstance(raw, dict):
        return BillingLadders()
    return BillingLadders(
        usage_rebate=_rungs(raw.get("usage_rebate")),
        prebuy_bundles=_rungs(raw.get("prebuy_bundles")),
    )


def rebate_rate_bps(ladders: BillingLadders, *, spend_micros: int) -> int:
    """The rebate rate that ``spend_micros`` earns — the highest rung it reaches, else **zero**.

    Zero is the honest answer for an unconfigured ladder *and* for spend below the first rung: in
    both cases pdpd was told of no rate that applies, so it applies none.
    """
    rate = 0
    for rung in ladders.usage_rebate:  # ascending, so the last match is the highest rung reached
        if spend_micros >= rung.min_spend_micros:
            rate = rung.rate_bps
        else:
            break
    return rate


def rebate_micros(ladders: BillingLadders, *, spend_micros: int) -> int:
    """The rebate a month's ``spend_micros`` earns, in micro-USD — **rounded down**.

    ``spend * rate_bps // 10_000``, floored, so pdpd's payout is never a fraction of a micro above
    the exact rate: the rounding, at most one micro, falls on pdpd rather than over-crediting a
    merchant against a number no one decided. Non-positive spend earns nothing.
    """
    if spend_micros <= 0:
        return 0
    return spend_micros * rebate_rate_bps(ladders, spend_micros=spend_micros) // BPS_DIVISOR


def prebuy_discount_bps(ladders: BillingLadders, *, credit_micros: int) -> int:
    """The discount a pre-buy of ``credit_micros`` earns: the deepest rung reached, else the floor.

    The floor (:data:`PREBUY_FLOOR_DISCOUNT_BPS`, the ruled 25%) is the minimum every bundle gets;
    a configured rung only ever makes a larger bundle *cheaper*, never dearer. So a rung whose rate
    is below the floor is ignored — a "deeper" discount that was shallower than the floor would be a
    worse deal than the merchant is guaranteed, which the floor exists to prevent.
    """
    best = PREBUY_FLOOR_DISCOUNT_BPS
    for rung in ladders.prebuy_bundles:  # ascending by threshold
        if credit_micros >= rung.min_spend_micros:
            best = max(best, rung.rate_bps)
        else:
            break
    return best
