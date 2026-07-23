"""Component: the tenant boundary on the new group-rule / needs-review HTTP routes (#99).

Store is the tenant boundary (invariant (e), issue #99 Preserve, and the router docstring's
"Store-scoped"). ``require_membership`` proves the caller belongs to the store in the *path* — it
says nothing about whether a ``rule_id`` / ``review_id`` named in the path belongs to that store.
The only guard against a store-A member naming store-B's entity id under their own store path is the
store-scoped ``WHERE`` clause inside the service lookup (``get_group_rule`` /
``relevance.resolve_review``). This test pins that guard over HTTP with a **real second tenant**.

Mutation this pins (each mutated ALONE makes a test here fail):

* drop the ``SourceGroupRule.store_id == store_id`` clause in
  :func:`pdpd.sources.group_rule.get_group_rule` → the store-A DELETE / resolve reaches store-B's
  rule → ``test_deleting_another_stores_group_rule_is_a_404_and_deletes_nothing`` fails (the rule is
  gone / the call is 200 not 404);
* drop the ``RelevanceReview.store_id == store_id`` clause in
  :func:`pdpd.sources.relevance.resolve_review` → the store-A resolve reaches store-B's open review
  → ``test_resolving_another_stores_review_is_a_404_and_resolves_nothing`` fails (the review flips
  to resolved / the call is 200 not 404).

Mirrors the sibling unit-3 watch test
``test_linking_another_stores_pdp_is_a_404_and_attaches_nothing``.
"""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from seed import seed_connected_store

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.group_rules import RelevanceReview, SourceGroupRule
from pdpd.db.models.sources import ExternalSource
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.sources import group_rule as group_rule_service
from pdpd.sources import relevance as relevance_service

pytestmark = pytest.mark.component


def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str) -> str:
    r = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()["store_id"]


def _seed_victim_rule_and_review(engine) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """A real second tenant with an own group rule and an own OPEN needs-review item.

    Returns ``(store_id, rule_id, review_id)``.
    """
    victim = seed_connected_store(engine, email="victim-99@other.example")
    with build_sessionmaker(engine)() as db:
        payload = {
            "identifiers": {},
            "fields": {},
            "rows": [],
            "text": "victim brake pads",
            "warnings": [],
        }
        raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        source = ExternalSource(
            store_id=victim.store_id,
            kind="spreadsheet",
            origin="victim.csv",
            content_hash=hashlib.sha256(raw).hexdigest(),
            extractor="csv",
            status="ingested",
            payload=payload,
            attestation_version="placeholder-v0",
            attested_by=victim.user_id,
        )
        db.add(source)
        db.flush()

        pdp = Pdp(
            store_id=victim.store_id,
            platform_product_id="gid://shopify/Product/7777",
            url="https://other.example/p/7777",
        )
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=victim.store_id,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": "victim body"}),
                fields={"description": "victim body"},
                kind="baseline",
                provenance="pdpd_push",
            )
        )

        rule = group_rule_service.create_group_rule(
            db,
            store_id=victim.store_id,
            source_id=source.id,
            user_id=victim.user_id,
            predicate_kind="brand",
            predicate_value="Bosch",
        )

        review = RelevanceReview(
            store_id=victim.store_id,
            source_id=source.id,
            pdp_id=pdp.id,
            source_content_hash=source.content_hash,
            product_content_hash="product-hash-victim",
            status="open",
            reason_code=relevance_service.REASON_MODEL_UNCERTAIN,
            features={},
        )
        db.add(review)
        db.flush()
        db.commit()
        return victim.store_id, rule.id, review.id


def test_deleting_another_stores_group_rule_is_a_404_and_deletes_nothing(
    wired_app, migrated_instance
):
    """A store-A member naming store-B's ``rule_id`` under store A's path gets 404; B's rule lives.

    Membership in store A is not permission to reach store B's rule. The sole cross-tenant guard is
    the ``store_id`` clause in ``get_group_rule`` — this pins it over HTTP.
    """
    engine = migrated_instance.engine
    _victim_store, victim_rule_id, _victim_review_id = _seed_victim_rule_and_review(engine)

    client = TestClient(wired_app)
    csrf = _signup(client, "attacker-del@x.example")
    store_a = _connect(client, csrf)

    # DELETE the victim's rule id, under store A's own path — a cross-tenant reach.
    r = client.delete(
        f"/stores/{store_a}/group-rules/{victim_rule_id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == {"reason": "rule_not_found"}

    # The victim's rule is untouched — nothing was deleted across the boundary.
    with build_sessionmaker(engine)() as db:
        assert db.get(SourceGroupRule, victim_rule_id) is not None


def test_resolving_another_stores_group_rule_is_a_404(wired_app, migrated_instance):
    """POST resolve on store-B's rule under store A's path is a 404 (A holds the add-on, so the gate
    is passed and the store-scoped lookup is what refuses)."""
    engine = migrated_instance.engine
    _victim_store, victim_rule_id, _victim_review_id = _seed_victim_rule_and_review(engine)

    client = TestClient(wired_app)
    csrf = _signup(client, "attacker-resolve@x.example")
    store_a = _connect(client, csrf)
    # Store A subscribes to the add-on, so the resolve route passes its entitlement gate and reaches
    # the store-scoped rule lookup — the boundary, not the gate, must be what refuses.
    sub = client.post(
        f"/stores/{store_a}/addons/external-sources/subscribe",
        headers={"X-CSRF-Token": csrf},
    )
    assert sub.status_code == 200, sub.text

    r = client.post(
        f"/stores/{store_a}/group-rules/{victim_rule_id}/resolve",
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == {"reason": "rule_not_found"}


def test_resolving_another_stores_review_is_a_404_and_resolves_nothing(
    wired_app, migrated_instance
):
    """A store-A member resolving store-B's ``review_id`` gets 404; B's review stays open.

    The sole cross-tenant guard is the ``store_id`` clause in ``relevance.resolve_review`` — this
    pins it over HTTP.
    """
    engine = migrated_instance.engine
    _victim_store, _victim_rule_id, victim_review_id = _seed_victim_rule_and_review(engine)

    client = TestClient(wired_app)
    csrf = _signup(client, "attacker-review@x.example")
    store_a = _connect(client, csrf)

    r = client.post(
        f"/stores/{store_a}/relevance/reviews/{victim_review_id}/resolve",
        json={"resolution": "accept"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == {"reason": "review_not_found"}

    # The victim's review is untouched — still open, never resolved across the boundary.
    with build_sessionmaker(engine)() as db:
        row = db.get(RelevanceReview, victim_review_id)
        assert row.status == "open"
        assert row.resolution is None
        assert row.resolved_by is None
