"""Minimal auth lockout tracker — threshold from config, window-based expiry (spec 06 §5)."""

from __future__ import annotations

import pytest

from pdpd.auth.config import AuthConfig
from pdpd.auth.lockout import LockoutTracker

pytestmark = pytest.mark.unit


def test_locks_after_threshold_failures():
    tracker = LockoutTracker(AuthConfig(max_failed_attempts=3, lockout_window_seconds=60))
    assert tracker.is_locked("a@x.com") is False
    for _ in range(3):
        tracker.record_failure("a@x.com")
    assert tracker.is_locked("a@x.com") is True


def test_reset_clears_the_lock():
    tracker = LockoutTracker(AuthConfig(max_failed_attempts=2, lockout_window_seconds=60))
    tracker.record_failure("a@x.com")
    tracker.record_failure("a@x.com")
    assert tracker.is_locked("a@x.com") is True
    tracker.reset("a@x.com")
    assert tracker.is_locked("a@x.com") is False


def test_is_case_insensitive_on_identifier():
    tracker = LockoutTracker(AuthConfig(max_failed_attempts=1, lockout_window_seconds=60))
    tracker.record_failure("Alice@X.com")
    assert tracker.is_locked("alice@x.com") is True


def test_failures_age_out_of_the_window():
    tracker = LockoutTracker(AuthConfig(max_failed_attempts=1, lockout_window_seconds=0))
    tracker.record_failure("a@x.com")
    # a zero-length window means the recorded failure is immediately stale
    assert tracker.is_locked("a@x.com") is False
