"""The anti-abuse guardrails: generous defaults, Ry-editable, honest — and never a cap.

Three properties this backstop must hold (spec 01 §19, spec 06 §5), each with a counterfactual:

* the thresholds are **never hard-coded** — code defaults, overridable by a Ry-editable file;
* a trip is **honest about being a pause**, not a spend cap — its payload carries no money field
  and a code no client could mistake for the merchant's own brake;
* it trips on **abuse-level volume** and not before, so no honest human meets it.
"""

from __future__ import annotations

import json

import pytest

from pdpd.guardrails import config as gc
from pdpd.guardrails.limiter import FAIR_USE_PAUSE, FairUseLimiter, GuardrailTripped

pytestmark = pytest.mark.unit


# --- config: defaults in code, overridable by Ry -----------------------------------------------
def test_defaults_govern_the_two_abuse_prone_actions():
    """Both guarded actions have a code default — no action is left ungoverned by omission."""
    cfg = gc.default_guardrail_config()
    assert cfg.rule(gc.NL_TURN) is not None
    assert cfg.rule(gc.BULK_RUN_OPEN) is not None
    # Sized as a backstop, not a quota: far above any human minute.
    assert cfg.rule(gc.NL_TURN).limit >= 100
    assert cfg.rule(gc.NL_TURN).scope == "user"
    assert cfg.rule(gc.BULK_RUN_OPEN).scope == "store"


def test_an_unguarded_action_has_no_rule():
    """A guardrail governs only what it names; anything else is ungoverned, never a default-deny."""
    assert gc.default_guardrail_config().rule("something_unlisted") is None


def test_ry_can_edit_a_threshold_via_the_config_file(temp_config):
    """A real number in ``guardrails.json`` overrides the code default for that action only.

    **Counterfactual:** without the file read, the override below is ignored and the loaded limit is
    the code default (240), so the assertion fails.
    """
    temp_config.config_dir.mkdir(parents=True, exist_ok=True)
    (temp_config.config_dir / gc.GUARDRAIL_CONFIG_FILE).write_text(
        json.dumps({"nl_turn": {"limit": 999, "window_seconds": 30}}), encoding="utf-8"
    )
    cfg = gc.load_guardrail_config(temp_config)
    assert cfg.rule(gc.NL_TURN).limit == 999
    assert cfg.rule(gc.NL_TURN).window_seconds == 30
    # The action the file did not mention keeps its code default.
    assert (
        cfg.rule(gc.BULK_RUN_OPEN).limit
        == gc.default_guardrail_config().rule(gc.BULK_RUN_OPEN).limit
    )


def test_a_malformed_knob_falls_back_and_never_configures_a_hittable_zero(temp_config):
    """A non-positive or non-integer knob drops back to the code default — a guardrail can't be
    configured down to a merchant-hitting zero, and a garbage file loosens nothing silently.

    **Counterfactual:** accept the file's ``0`` and the limit becomes 0, tripping every honest
    request — the opposite of a backstop. The fallback is what this asserts against.
    """
    temp_config.config_dir.mkdir(parents=True, exist_ok=True)
    (temp_config.config_dir / gc.GUARDRAIL_CONFIG_FILE).write_text(
        json.dumps({"nl_turn": {"limit": 0, "window_seconds": "soon"}}), encoding="utf-8"
    )
    cfg = gc.load_guardrail_config(temp_config)
    default = gc.default_guardrail_config().rule(gc.NL_TURN)
    assert cfg.rule(gc.NL_TURN).limit == default.limit
    assert cfg.rule(gc.NL_TURN).window_seconds == default.window_seconds


def test_a_missing_file_is_the_code_defaults(temp_config):
    """No file at all yields the shipped backstop, unchanged."""
    cfg = gc.load_guardrail_config(temp_config)
    assert cfg.rule(gc.NL_TURN).limit == gc.default_guardrail_config().rule(gc.NL_TURN).limit


# --- limiter: trips on volume, and says what it is ---------------------------------------------
def _limiter(limit: int, window: int, scope: str = "store") -> FairUseLimiter:
    cfg = gc.GuardrailConfig(
        rules={"probe": gc.GuardrailRule(limit=limit, window_seconds=window, scope=scope)}
    )
    return FairUseLimiter(cfg)


def test_allows_up_to_the_limit_then_pauses_the_next():
    """``limit`` events pass; the ``limit + 1``-th in the window is paused.

    **Counterfactual:** off-by-one the guard (``>`` for ``>=``) and the 4th call below passes,
    so the guardrail admits one more than it should — this fails.
    """
    limiter = _limiter(limit=3, window=60)
    for i in range(3):
        limiter.check("probe", "store-x", now=100.0 + i)  # the first three are fine
    with pytest.raises(GuardrailTripped):
        limiter.check("probe", "store-x", now=103.0)


def test_the_window_slides_so_old_events_stop_counting():
    """Events older than the window fall out of the count — a pause is temporary, not a ban.

    **Counterfactual:** drop the prune and the three old events still count, so the call after the
    window has passed trips instead of passing.
    """
    limiter = _limiter(limit=3, window=60)
    for i in range(3):
        limiter.check("probe", "store-x", now=0.0 + i)
    # 61s after the first event, the window holds none of them — the request passes.
    limiter.check("probe", "store-x", now=61.0)


def test_keys_are_isolated():
    """A busy key never pauses a quiet one — one abusive seat is paused alone."""
    limiter = _limiter(limit=1, window=60)
    limiter.check("probe", "store-a", now=0.0)
    with pytest.raises(GuardrailTripped):
        limiter.check("probe", "store-a", now=0.1)
    # A different key is untouched.
    limiter.check("probe", "store-b", now=0.2)


def test_an_unguarded_action_is_never_paused():
    """No rule → no guardrail: the limiter records nothing and raises nothing."""
    limiter = _limiter(limit=1, window=60)
    for _ in range(1000):
        limiter.check("no_such_action", "store-x")  # never raises


def test_a_trip_is_honest_about_being_a_pause_and_not_a_cap():
    """The refusal carries the pause code and timing — and **no money field** a client could render
    as the merchant's spend cap (the two mechanisms must never degrade to one sentence).

    **Counterfactual:** add a ``cap``/``spent``/``balance`` key to ``payload()`` and this fails —
    that key is exactly what would let a guardrail impersonate the merchant's own brake.
    """
    limiter = _limiter(limit=1, window=60, scope="user")
    limiter.check("probe", "k", now=0.0)
    with pytest.raises(GuardrailTripped) as excinfo:
        limiter.check("probe", "k", now=0.1)
    payload = excinfo.value.payload()
    assert payload["error"] == FAIR_USE_PAUSE
    assert payload["guardrail"] == "probe"
    assert payload["scope"] == "user"
    assert payload["limit"] == 1
    assert payload["window_seconds"] == 60
    assert payload["retry_after_seconds"] >= 1
    forbidden_fields = {"cap", "cap_micros", "spent", "spent_micros", "balance", "balance_micros"}
    assert forbidden_fields.isdisjoint(payload), payload


def test_a_paused_request_does_not_push_the_retry_estimate_further_out():
    """A tripped request is not recorded, so hammering the paused endpoint does not keep the
    retry-after growing — the estimate counts from the oldest *allowed* event."""
    limiter = _limiter(limit=1, window=60)
    limiter.check("probe", "k", now=0.0)
    with pytest.raises(GuardrailTripped) as first:
        limiter.check("probe", "k", now=10.0)
    with pytest.raises(GuardrailTripped) as second:
        limiter.check("probe", "k", now=10.0)
    # Same instant, same oldest allowed event → the same retry estimate, not a larger one.
    assert first.value.retry_after_seconds == second.value.retry_after_seconds
