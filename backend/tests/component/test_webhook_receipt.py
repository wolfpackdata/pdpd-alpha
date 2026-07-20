"""Inbound webhook receipt end to end (spec 06 §4, spec 01 §2).

The signature-verified, idempotent, replay-safe receipt: a valid delivery enqueues a refresh
and records a receipt; a replay of the same delivery is an idempotent no-op; a bad signature is
refused and stores nothing.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from seed import seed_connected_store
from sqlalchemy import func, select

from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.jobs import Job
from pdpd.db.models.webhooks import WebhookReceipt
from pdpd.db.session import build_sessionmaker

pytestmark = pytest.mark.component

HMAC_HEADER = "X-Shopify-Hmac-SHA256"
DELIVERY_HEADER = "X-Shopify-Webhook-Id"


def _signed(topic: str = "product.update", product_id: str = "gid://shopify/Product/1000"):
    payload = json.dumps({"topic": topic, "product_id": product_id}).encode("utf-8")
    return payload, MockShopifyTransport.sign(payload)


def _counts(engine, store_id) -> tuple[int, int]:
    maker = build_sessionmaker(engine)
    with maker() as db:
        receipts = int(
            db.scalar(
                select(func.count())
                .select_from(WebhookReceipt)
                .where(WebhookReceipt.store_id == store_id)
            )
            or 0
        )
        jobs = int(
            db.scalar(select(func.count()).select_from(Job).where(Job.store_id == store_id)) or 0
        )
    return receipts, jobs


def test_valid_delivery_enqueues_refresh_and_records_receipt(wired_app, migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    client = TestClient(wired_app)
    payload, sig = _signed()

    r = client.post(
        f"/webhooks/shopify/{seeded.store_id}",
        content=payload,
        headers={HMAC_HEADER: sig, DELIVERY_HEADER: "delivery-1"},
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "accepted"
    assert body["job_id"]
    assert body["topic"] == "product.update"

    receipts, jobs = _counts(engine, seeded.store_id)
    assert receipts == 1
    assert jobs == 1  # a refresh ingest job

    maker = build_sessionmaker(engine)
    with maker() as db:
        job = db.scalar(select(Job).where(Job.store_id == seeded.store_id))
        assert job.kind == "ingest" and job.payload["mode"] == "refresh"
        receipt = db.scalar(
            select(WebhookReceipt).where(WebhookReceipt.store_id == seeded.store_id)
        )
        assert receipt.dedupe_key == "delivery-1"
        assert receipt.enqueued_job_id == job.id


def test_replay_of_same_delivery_is_idempotent(wired_app, migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    client = TestClient(wired_app)
    payload, sig = _signed()
    headers = {HMAC_HEADER: sig, DELIVERY_HEADER: "delivery-42"}

    first = client.post(f"/webhooks/shopify/{seeded.store_id}", content=payload, headers=headers)
    assert first.status_code == 202

    # Same delivery id again — a replay. It must change nothing.
    replay = client.post(f"/webhooks/shopify/{seeded.store_id}", content=payload, headers=headers)
    assert replay.status_code == 200, replay.text

    receipts, jobs = _counts(engine, seeded.store_id)
    assert receipts == 1  # not two
    assert jobs == 1  # no second refresh enqueued


def test_bad_signature_is_refused_and_stores_nothing(wired_app, migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    client = TestClient(wired_app)
    payload, _ = _signed()

    r = client.post(
        f"/webhooks/shopify/{seeded.store_id}",
        content=payload,
        headers={HMAC_HEADER: "not-a-valid-signature", DELIVERY_HEADER: "delivery-x"},
    )
    assert r.status_code == 401, r.text

    receipts, jobs = _counts(engine, seeded.store_id)
    assert receipts == 0
    assert jobs == 0


def test_unknown_store_is_404(wired_app, migrated_instance):
    client = TestClient(wired_app)
    payload, sig = _signed()
    r = client.post(
        "/webhooks/shopify/00000000-0000-0000-0000-000000000000",
        content=payload,
        headers={HMAC_HEADER: sig, DELIVERY_HEADER: "d"},
    )
    assert r.status_code == 404


def test_second_distinct_delivery_coalesces_onto_the_pending_refresh(wired_app, migrated_instance):
    engine = migrated_instance.engine
    seeded = seed_connected_store(engine)
    client = TestClient(wired_app)
    payload, sig = _signed()

    client.post(
        f"/webhooks/shopify/{seeded.store_id}",
        content=payload,
        headers={HMAC_HEADER: sig, DELIVERY_HEADER: "d-1"},
    )
    # A *different* delivery while the refresh is still pending: recorded, but coalesced onto
    # the same in-flight ingest job (no redundant re-page piled up).
    payload2, sig2 = _signed(product_id="gid://shopify/Product/1001")
    r = client.post(
        f"/webhooks/shopify/{seeded.store_id}",
        content=payload2,
        headers={HMAC_HEADER: sig2, DELIVERY_HEADER: "d-2"},
    )
    assert r.status_code == 202

    receipts, jobs = _counts(engine, seeded.store_id)
    assert receipts == 2  # both deliveries recorded
    assert jobs == 1  # but one coalesced refresh job
