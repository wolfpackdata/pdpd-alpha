"""The fetch seam — recording, no egress, single-flight self-rate-limit (ADR 0004, #96).

Postgres-free coverage of :mod:`pdpd.sources.fetcher`:

* :class:`RecordingMockFetcher` logs every request and **raises on an unregistered URL** rather than
  reaching out — the "no real network egress" guarantee, made structural.
* :class:`SingleFlightRateLimiter` spaces successive fetches by the minimum interval (proven with a
  fake clock — no real sleeping), passes the log through, and is strictly one-fetch-in/one-out so it
  can never turn a single fetch into a crawl.
"""

from __future__ import annotations

import pytest

from pdpd.sources.fetcher import (
    FetchError,
    RecordingMockFetcher,
    SingleFlightRateLimiter,
)

pytestmark = pytest.mark.unit


def test_mock_records_requests_and_returns_registered_body():
    fetcher = RecordingMockFetcher()
    fetcher.register("https://acme.com/p/1", "<html>hi</html>")
    resp = fetcher.fetch("https://acme.com/p/1")
    assert resp.status == 200
    assert resp.body == b"<html>hi</html>"
    assert fetcher.request_log == ("https://acme.com/p/1",)


def test_mock_raises_on_unregistered_url_no_egress():
    fetcher = RecordingMockFetcher()
    with pytest.raises(FetchError):
        fetcher.fetch("https://unstaged.example/x")
    # The attempt is still logged — a test can prove *whether* a fetch was attempted at all.
    assert fetcher.request_log == ("https://unstaged.example/x",)


def test_rate_limiter_spaces_successive_fetches_with_fake_clock():
    clock = {"t": 0.0}
    slept: list[float] = []

    def monotonic() -> float:
        return clock["t"]

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock["t"] += seconds  # a real sleep would advance the clock; model that

    inner = RecordingMockFetcher()
    inner.register("https://acme.com/a", "A")
    inner.register("https://acme.com/b", "B")
    limiter = SingleFlightRateLimiter(
        inner, min_interval_seconds=1.0, sleep=sleep, monotonic=monotonic
    )

    limiter.fetch("https://acme.com/a")  # first fetch: no wait
    assert slept == []
    limiter.fetch("https://acme.com/b")  # immediate second fetch: waits the full interval
    assert slept == [1.0]
    # One-in-one-out: the limiter added no extra requests.
    assert inner.request_log == ("https://acme.com/a", "https://acme.com/b")
    assert limiter.request_log == inner.request_log


def test_rate_limiter_does_not_wait_when_interval_elapsed():
    clock = {"t": 0.0}
    slept: list[float] = []
    inner = RecordingMockFetcher()
    inner.register("https://acme.com/a", "A")
    inner.register("https://acme.com/b", "B")
    limiter = SingleFlightRateLimiter(
        inner,
        min_interval_seconds=1.0,
        sleep=lambda s: slept.append(s),
        monotonic=lambda: clock["t"],
    )
    limiter.fetch("https://acme.com/a")
    clock["t"] = 5.0  # plenty of time passes before the next fetch
    limiter.fetch("https://acme.com/b")
    assert slept == []  # no throttle needed
