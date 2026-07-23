"""The source-fetch seam — the one place an external URL is retrieved (ADR 0004, ADR 0006/0009).

Web ingest is **one fetch of one attested URL**. This seam is that boundary: every outbound
request pdpd makes for an external source passes through a :class:`SourceFetcher`, so "at most one
fetch, self-rate-limited, no crawl" is enforced in one auditable place rather than trusted to each
caller. It mirrors the platform-adapter transport: the mock *is* the network until go-live.

Two implementations ship:

* :class:`RecordingMockFetcher` — the build/test fetcher. It serves canned responses from an
  in-memory map and **records every request in a log**, so a test can assert exactly how many
  fetches happened and to which URLs (the acceptance's "no fetch on a refusal", "fetched at most
  once", "no second request/sitemap/discovery"). It performs **no real network I/O of any kind** —
  an unregistered URL raises rather than reaching out (the no-egress guarantee).
* :class:`SingleFlightRateLimiter` — a decorator enforcing the *self-rate-limit* and the
  single-fetch courtesy: a minimum interval between fetches, applied around whatever fetcher it
  wraps. The real go-live fetcher (a thin ``httpx`` GET, ADR 0009) drops in behind
  :class:`SourceFetcher` unchanged and is wrapped by the same limiter.

There is no crawl method here on purpose: the seam exposes ``fetch(url)`` and nothing else. There
is no ``fetch_sitemap``, no ``discover``, no ``fetch_many`` — the absence is the enforcement.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class FetchResponse:
    """One fetched document — status, final URL, content type, and the body bytes.

    ``final_url`` is where the body actually came from; a real fetcher sets it after redirects so a
    caller can see the URL was not silently swapped. The mock sets it equal to the requested URL.
    """

    status: int
    final_url: str
    content_type: str
    body: bytes


class FetchError(Exception):
    """A fetch could not be performed (unreachable, blocked at the transport, or unregistered)."""


@runtime_checkable
class SourceFetcher(Protocol):
    """The single outbound-fetch surface for external sources. ``fetch`` — and only ``fetch``."""

    def fetch(self, url: str) -> FetchResponse:
        """Retrieve ``url`` **once** and return the response. Never crawls, never follows links."""
        ...

    @property
    def request_log(self) -> tuple[str, ...]:
        """Every URL this fetcher was asked to fetch, in order — the audit trail tests assert on."""
        ...


class RecordingMockFetcher:
    """A network-free fetcher that serves canned bodies and logs every request (build/test only).

    Register responses with :meth:`register`; every :meth:`fetch` appends to :attr:`request_log`
    whether or not a response is registered. An unregistered URL raises :class:`FetchError` — the
    mock never reaches the network, so a URL the test did not stage cannot silently succeed and
    cannot leak egress. This is the standing "no real network egress" guarantee, made structural.
    """

    def __init__(self) -> None:
        self._responses: dict[str, FetchResponse] = {}
        self._log: list[str] = []

    def register(
        self,
        url: str,
        body: bytes | str,
        *,
        status: int = 200,
        content_type: str = "text/html; charset=utf-8",
    ) -> None:
        """Stage the response :meth:`fetch` will return for ``url``."""
        payload = body.encode("utf-8") if isinstance(body, str) else body
        self._responses[url] = FetchResponse(
            status=status, final_url=url, content_type=content_type, body=payload
        )

    def fetch(self, url: str) -> FetchResponse:
        self._log.append(url)
        response = self._responses.get(url)
        if response is None:
            raise FetchError(
                f"no response registered for {url!r} — the mock fetcher performs no network I/O"
            )
        return response

    @property
    def request_log(self) -> tuple[str, ...]:
        return tuple(self._log)


class SingleFlightRateLimiter:
    """Wrap a fetcher to enforce a minimum interval between fetches — the self-rate-limit courtesy.

    ADR 0004: pdpd self-rate-limits the one fetch as courtesy. This is that throttle, at the seam,
    so it holds for the mock *and* the real httpx fetcher without either knowing about it. It does
    not add or dedupe requests — one ``fetch`` in, one delegated ``fetch`` out — it only spaces
    them, so it can never turn a single-fetch ingest into a crawl. The request log is the wrapped
    fetcher's, unchanged.
    """

    def __init__(
        self,
        inner: SourceFetcher,
        *,
        min_interval_seconds: float = 1.0,
        sleep=time.sleep,
        monotonic=time.monotonic,
    ) -> None:
        self._inner = inner
        self._min_interval = max(0.0, min_interval_seconds)
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_at: float | None = None

    @property
    def inner(self) -> SourceFetcher:
        """The fetcher being throttled — how a caller reaches the backing mock to stage a body."""
        return self._inner

    def fetch(self, url: str) -> FetchResponse:
        if self._last_at is not None and self._min_interval > 0:
            elapsed = self._monotonic() - self._last_at
            wait = self._min_interval - elapsed
            if wait > 0:
                self._sleep(wait)
        self._last_at = self._monotonic()
        return self._inner.fetch(url)

    @property
    def request_log(self) -> tuple[str, ...]:
        return self._inner.request_log


__all__ = [
    "FetchResponse",
    "FetchError",
    "SourceFetcher",
    "RecordingMockFetcher",
    "SingleFlightRateLimiter",
]
