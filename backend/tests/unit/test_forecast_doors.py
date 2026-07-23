"""The forecast doors' headlines are the merchant's words, and one register (issue #86).

``ForecastDoors.tsx`` renders each ``door.headline`` **verbatim** — a server-authored sentence on a
merchant surface, the same shape as ``BucketPlan.announcement`` on the ordering screen. #86 found it
was the last such surface with **no vocabulary sweep on either side**. This is the backend half of
the guard the SPA's rendered-DOM sweep pairs with, exactly as
``test_the_announcement_is_written_in_merchant_words`` pairs with the ordering screen's.

The doors are built by :func:`pdpd.stores.bulk_forecast._doors`, a pure function of counts and a
:class:`~pdpd.stores.credits.StoreSpend`, so this needs no cluster.
"""

from __future__ import annotations

import uuid

import pytest

from pdpd.billing import pricing
from pdpd.stores import bulk_forecast
from pdpd.stores.credits import CapStatus, StoreSpend

pytestmark = pytest.mark.unit

#: The vocabulary the bulk surface may never use — mirrored from ``frontend/src/bulk/copy.ts``'s
#: ``FORBIDDEN_WORDS`` (and from ``test_bulk_buckets.py``, which guards the announcement the same
#: way). The doors escaped this check entirely until #86: they are the server's words, rendered
#: verbatim, so the same rule has to hold over them.
_FORBIDDEN_WORDS = (
    "agent",
    "judge",
    "commit",
    "deploy",
    "fan-out",
    "fan out",
    "fans out",
    "exemplar",
    "escalation",
    "escalated",
    "tier 1",
    "tier 2",
    "bucket",
    "guarantee",
    "guaranteed",
    "we verified",
    "fully checked",
    "checked everything",
    "all pages are correct",
)


def _assert_merchant_native(text: str) -> None:
    found = [word for word in _FORBIDDEN_WORDS if word in text.lower()]
    assert not found, f"{found} in: {text}"


def _breach_spend() -> StoreSpend:
    """A store whose daily headroom pays for only some of the run — a real breach, so all three
    doors are built (the pre-buy door is only *available* when there is a shortfall)."""
    tier = pricing.TIER_1
    return StoreSpend(
        store_id=uuid.uuid4(),
        tier=tier,
        unit_price_micros=pricing.unit_price_micros(tier),
        balance_micros=0,
        caps_removed=False,
        # $2.00 of daily headroom = 200 pages at $0.01; the run below wants 479.
        daily=CapStatus(window="daily", cap_micros=2_000_000, spent_micros=0, funded_micros=0),
        monthly=CapStatus(window="monthly", cap_micros=50_000_000, spent_micros=0, funded_micros=0),
    )


def test_the_forecast_door_headlines_are_written_in_merchant_words():
    """Every door headline the SPA renders verbatim, in the merchant's vocabulary.

    **Counterfactual:** put a machinery word back into any headline — e.g. change "a saved setup"
    to "a saved bulk action **fan-out**" in ``_doors`` — and this fails, naming the word back.
    Before it existed the doors were the one merchant surface with no sweep on either side (#86).
    """
    spend = _breach_spend()
    doors = bulk_forecast._doors(
        tier=spend.tier,
        billable_pages=479,
        forecast_micros=4_790_000,
        spend=spend,
        pages_before_cap=200,
    )
    assert len(doors) == 3
    for door in doors:
        _assert_merchant_native(door.headline)


def test_the_doors_keep_one_register_across_the_screen():
    """The register drift #86 flagged: the doors must say "your spending limit" and "a saved setup",
    the same words the rest of the screen uses — never "your cap" or "a saved bulk action".

    **Counterfactual:** revert either headline to "your cap" / "a saved bulk action" and this fails.
    """
    spend = _breach_spend()
    doors = bulk_forecast._doors(
        tier=spend.tier,
        billable_pages=479,
        forecast_micros=4_790_000,
        spend=spend,
        pages_before_cap=200,
    )
    joined = " ".join(d.headline for d in doors)
    assert "your cap" not in joined
    assert "saved bulk action" not in joined
    assert "your spending limit" in joined
    assert "a saved setup" in joined
