"""Unit-level checks for the worker/webhook plumbing that need no Postgres.

The queue and ingest behaviours are inherently database-shaped (SKIP LOCKED, transactions) and
live in the component suite; what is genuinely unit-testable here is the webhook dedupe-key
derivation and the worker's static dispatch wiring.
"""

from __future__ import annotations

import hashlib

import pytest

from pdpd.webhooks.receipt import _dedupe_key
from pdpd.workers.ingest import _progress, run_ingest
from pdpd.workers.lifetime import run_lifetime_sweep
from pdpd.workers.metrics import run_metrics_ingest
from pdpd.workers.runtime import DEFAULT_HANDLERS, DEFAULT_KINDS

pytestmark = pytest.mark.unit


def test_dedupe_key_prefers_delivery_id() -> None:
    assert _dedupe_key("delivery-123", b"whatever") == "delivery-123"


def test_dedupe_key_falls_back_to_payload_hash() -> None:
    payload = b'{"topic":"product.update"}'
    key = _dedupe_key(None, payload)
    assert key == "sha256:" + hashlib.sha256(payload).hexdigest()
    # Empty string delivery id is treated as absent (falls back to the hash).
    assert _dedupe_key("", payload) == key


def test_dedupe_key_is_stable_and_distinguishes_payloads() -> None:
    a = _dedupe_key(None, b"payload-a")
    b = _dedupe_key(None, b"payload-b")
    assert a != b
    assert _dedupe_key(None, b"payload-a") == a  # deterministic


def test_ingest_is_the_registered_handler_for_ingest_jobs() -> None:
    assert DEFAULT_KINDS == ("ingest", "lifetime", "bulk", "metrics", "watch")
    assert DEFAULT_HANDLERS["ingest"] is run_ingest
    # The draft/WIP lifetime sweep is a registered queue-job handler (spec 01 §4.3/§13).
    assert DEFAULT_HANDLERS["lifetime"] is run_lifetime_sweep
    # Platform-report ingestion (issue #63) is a plain adapter handler — no seams needed.
    assert DEFAULT_HANDLERS["metrics"] is run_metrics_ingest
    # The external-source watch tick (issue #98) needs the model, blob and fetch seams, so it
    # registers in the seam map — see the seam-handler test below.
    assert "watch" not in DEFAULT_HANDLERS


def test_bulk_jobs_dispatch_through_the_seam_handler_map() -> None:
    """``bulk`` needs blobs + a gateway, so it registers in the seam map, not the plain one.

    Keeping the two maps separate is what says ingest and the lifetime sweep have no business
    reaching a blob store or a model — the signature carries the constraint.
    """
    from pdpd.workers.bulk_revert import run_bulk_job
    from pdpd.workers.runtime import DEFAULT_SEAM_HANDLERS

    assert "bulk" not in DEFAULT_HANDLERS
    assert DEFAULT_SEAM_HANDLERS["bulk"] is run_bulk_job

    # The watch tick (issue #98) is the second seam handler: it needs the model gateway for the
    # flesh-out turn, blobs for the draft body, and the source-fetch seam for the one re-read.
    from pdpd.workers.watch import run_watch_job

    assert DEFAULT_SEAM_HANDLERS["watch"] is run_watch_job


def test_an_unknown_bulk_action_raises_rather_than_being_guessed_at() -> None:
    """Guessing what a bulk job meant to do to a live storefront is the one unsafe default."""
    from pdpd.db.models.jobs import Job
    from pdpd.workers.bulk_revert import UnknownBulkActionError, run_bulk_job

    job = Job(kind="bulk", payload={"action": "fan_out_a_rewrite"})
    with pytest.raises(UnknownBulkActionError):
        run_bulk_job(None, job, None, None)


def test_progress_shape_carries_the_fields_the_status_endpoint_reads() -> None:
    p = _progress("full", 12, 3, "paging", "30")
    assert p == {
        "mode": "full",
        "items_upserted": 12,
        "pages": 3,
        "phase": "paging",
        "next_cursor": "30",
    }
