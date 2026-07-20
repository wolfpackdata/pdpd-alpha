"""Unit: revert's pure surface — the intent's guarantees and the relaxed conflict check (#56).

No cluster, no adapter. These are the pieces of revert that can be pinned as *properties* rather
than as behaviour of a run: what a revert intent promises, and which of the your-page-changed
signals survive on a revert. The end-to-end guarantees are asserted over a real cluster in
``tests/component/test_revert.py``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest

from pdpd.stores import publish, revert

pytestmark = pytest.mark.unit


@dataclass
class _FakeVersion:
    """Just enough of a ``PdpVersion`` for :func:`revert_intent` — it only reads the id."""

    id: uuid.UUID


# --- the intent's guarantees ------------------------------------------------------------------
def test_the_default_intent_is_the_ordinary_paid_publish():
    """``PUSH_INTENT`` must be inert: adding the seam changed nothing about publishing."""
    intent = publish.PUSH_INTENT
    assert intent == publish.PublishIntent()
    assert intent.provenance == "pdpd_push"
    assert intent.meter is True
    assert intent.touches_media is True
    assert intent.shape_conflict_checks is True
    assert intent.revert_of_version_id is None
    assert intent.bulk_run_id is None
    assert intent.is_revert is False


def test_a_revert_intent_bills_nothing_and_points_at_what_it_restores():
    """FR-5's two headline promises, expressed structurally rather than trusted to a caller."""
    target = _FakeVersion(id=uuid.uuid4())
    intent = revert.revert_intent(target)

    assert intent.is_revert
    assert intent.provenance == "revert_of"
    # A revert costs no credits — the one publish path that records no meter event.
    assert intent.meter is False
    # The appended row points back at the version it restored (git-revert provenance).
    assert intent.revert_of_version_id == target.id


def test_a_revert_intent_neither_adds_nor_strips_media():
    """Media pdpd added survives a revert, and a revert does not sweep unrelated draft media out.

    Both halves come from the same switch: a revert is content-only, so it does not run the
    draft-media publish, and there is no code path by which it removes an asset — removal is
    always its own act (FR-5).
    """
    intent = revert.revert_intent(_FakeVersion(id=uuid.uuid4()))
    assert intent.touches_media is False


def test_a_revert_intent_carries_its_bulk_run_grouping():
    run_id = uuid.uuid4()
    intent = revert.revert_intent(_FakeVersion(id=uuid.uuid4()), bulk_run_id=run_id)
    assert intent.bulk_run_id == run_id


# --- the conflict check on a revert -------------------------------------------------------------
_LONG = "<p>" + ("A long marketing expansion of the original copy. " * 12) + "</p>"
_SHORT = "<p>The original two-line description.</p>"


def test_a_merchant_edit_underneath_us_still_refuses_a_revert():
    """The signal that matters most is the one revert keeps: the live page is not what we knew."""
    reason = publish.detect_conflict(
        last_known_desc=_LONG,
        live_desc=_LONG + "<p>A paragraph the merchant added by hand.</p>",
        candidate_desc=_SHORT,
        shape_checks=False,
    )
    assert reason is not None
    assert "changed since pdpd last read it" in reason


def test_reverting_to_a_shorter_version_is_not_a_conflict():
    """A revert that undoes an expansion is *supposed* to shrink the page.

    With the shape heuristics on, the destination being more than twice the proposal's length
    reads as a changed destination — which would refuse essentially every revert of an expansion.
    Both sides here are pdpd's own stored versions, so that signal is noise.
    """
    assert (
        publish.detect_conflict(
            last_known_desc=_LONG, live_desc=_LONG, candidate_desc=_SHORT, shape_checks=False
        )
        is None
    )
    # …and the very same inputs *do* trip the check on an ordinary publish. If this stops being
    # true the relaxation above has become meaningless rather than merely unnecessary.
    assert (
        publish.detect_conflict(
            last_known_desc=_LONG, live_desc=_LONG, candidate_desc=_SHORT, shape_checks=True
        )
        is not None
    )


def test_reverting_to_a_version_with_fewer_links_is_not_a_conflict():
    live = '<p>See our <a href="https://example.com/care">care guide</a> and <a href="https://example.com/faq">FAQ</a>.</p>'  # noqa: E501
    target = "<p>See our care guide.</p>"
    assert (
        publish.detect_conflict(
            last_known_desc=live, live_desc=live, candidate_desc=target, shape_checks=False
        )
        is None
    )
    assert (
        publish.detect_conflict(
            last_known_desc=live, live_desc=live, candidate_desc=target, shape_checks=True
        )
        is not None
    )


def test_shape_checks_default_to_on_so_publish_is_unchanged():
    """The parameter is opt-*out*: no existing caller silently loses a guardrail."""
    blank_live = "<p></p>"
    assert (
        publish.detect_conflict(
            last_known_desc=blank_live, live_desc=blank_live, candidate_desc=_SHORT
        )
        is not None
    )
