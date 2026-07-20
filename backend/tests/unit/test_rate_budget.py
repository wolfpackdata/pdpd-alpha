"""The per-store rate-budget seam (spec 04 §1) in isolation."""

from __future__ import annotations

import pytest

from pdpd.adapters.errors import RateBudgetExceeded
from pdpd.adapters.normalized import WRITABLE_FIELDS, PdpField
from pdpd.adapters.rate_budget import FixedRateBudget, RateBudget, UnlimitedRateBudget

pytestmark = pytest.mark.unit


def test_unlimited_budget_never_throttles() -> None:
    budget = UnlimitedRateBudget()
    assert isinstance(budget, RateBudget)
    for _ in range(1000):
        budget.consume("read_product")
    assert budget.remaining is None


def test_fixed_budget_depletes_then_blocks() -> None:
    budget = FixedRateBudget(2)
    assert isinstance(budget, RateBudget)
    budget.consume("a")
    budget.consume("b")
    assert budget.remaining == 0
    with pytest.raises(RateBudgetExceeded):
        budget.consume("c")


def test_fixed_budget_rejects_over_cost() -> None:
    budget = FixedRateBudget(1)
    with pytest.raises(RateBudgetExceeded):
        budget.consume("expensive", cost=2)
    assert budget.remaining == 1  # a rejected call spends nothing


def test_zero_budget_blocks_first_call() -> None:
    with pytest.raises(RateBudgetExceeded):
        FixedRateBudget(0).consume("first")


def test_title_is_not_a_writable_field() -> None:
    # Hard constraint 2, at the type level: the title can never be a write target.
    assert PdpField.TITLE_READONLY not in WRITABLE_FIELDS
    assert PdpField.DESCRIPTION in WRITABLE_FIELDS
