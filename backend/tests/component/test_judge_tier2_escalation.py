"""Component: tier-2 escalation, the triage cache, and escalation metering (issue #42).

Over a wired app + real Postgres: run the deterministic tier-1 judge on a rewrite that drops an
unnamed widget, then run tier 2 through the **stub** gateway and assert the whole contract lands on
a real cluster:

* fail-closed — the unknown stays protected, the verdict is still a hard fail (``tier_reached==2``);
* the escalation is metered into ``usage_event`` (one row, the token accounting, the model tier);
* the triage cache holds — the same widget on a second SKU makes **no** second gateway call;
* the veto invariant — even a confident, "harmless" model answer cannot flip a hard fail to pass.
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.identity import User
from pdpd.db.models.usage import EntityTriage, UsageEvent
from pdpd.db.session import build_sessionmaker
from pdpd.judge import judge_tier1
from pdpd.seams.model_gateway import ModelGateway, ModelResult, StubModelGateway
from pdpd.stores.judge_tier2 import TRIAGE_OPERATION, escalate_and_classify

pytestmark = pytest.mark.component

# A rewrite that drops an unnamed custom-element widget — a hard fail tier 1 cannot name.
WIDGET = '<review-widget data-product-id="{pid}" class="rw-mount"></review-widget>'
_INTRO = '<p class="prose">Nordic wool throw — warm, heavy, honest.</p>'
ORIGINAL = f"{_INTRO}{WIDGET.format(pid='100001')}"
DROPPED = '<p class="prose">Nordic wool throw — warm, heavy, honest, and beautifully made.</p>'


class CountingGateway:
    """Wraps a gateway and counts how many real completions were made (cache-hit assertion)."""

    def __init__(self, inner: ModelGateway) -> None:
        self.inner = inner
        self.calls = 0

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        self.calls += 1
        return self.inner.complete(prompt, system=system)


class HarmlessJsonGateway:
    """A gateway that returns a confident 'this is harmless' classification — the veto adversary."""

    model_name = "fake-json-v0"

    def complete(self, prompt: str, *, system: str | None = None) -> ModelResult:
        payload = {
            "category": "decorative",
            "label": "a decorative divider",
            "load_bearing": False,
            "explanation": "Our model thinks this element is purely decorative.",
            "repair": "You can leave it out if you like.",
            "confidence": 0.99,
        }
        text = json.dumps(payload)
        return ModelResult(text=text, input_tokens=7, output_tokens=3, model=self.model_name)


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


def _user_id(engine, email: str) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        return db.scalar(select(User.id).where(User.email == email))


def _bootstrap(client: TestClient, engine, email: str) -> tuple[uuid.UUID, uuid.UUID]:
    csrf = _signup(client, email)
    store_id = uuid.UUID(_connect(client, csrf))
    return store_id, _user_id(engine, email)


def test_stub_escalation_protects_and_meters(wired_app, migrated_instance):
    engine = migrated_instance.engine
    store_id, user_id = _bootstrap(TestClient(wired_app), engine, "tier2-meter@app.example")

    verdict = judge_tier1(ORIGINAL, DROPPED)
    assert verdict.blocks_publish

    gateway = CountingGateway(StubModelGateway())
    with build_sessionmaker(engine)() as db:
        outcome = escalate_and_classify(
            db,
            store_id=store_id,
            original_body=ORIGINAL,
            candidate_body=DROPPED,
            verdict=verdict,
            gateway=gateway,
            user_id=user_id,
        )
        db.commit()

    # Fail-closed: the unknown stayed protected; a model call could not lower the outcome.
    assert outcome.verdict.outcome == "hard_fail"
    assert outcome.verdict.tier_reached == 2
    assert outcome.escalations == 1
    assert outcome.cache_hits == 0
    assert gateway.calls == 1
    # The stub is never trusted → the classification is the protective default.
    assert outcome.classifications[0].confident is False

    with build_sessionmaker(engine)() as db:
        events = db.scalars(select(UsageEvent).where(UsageEvent.store_id == store_id)).all()
        assert len(events) == 1
        ev = events[0]
        assert ev.kind == "model_call"
        assert ev.operation == TRIAGE_OPERATION
        assert ev.user_id == user_id
        assert ev.model == StubModelGateway.model_name
        assert ev.input_tokens > 0 and ev.output_tokens > 0
        assert ev.attributes["model_tier"] == "small"
        assert ev.attributes["cache"] == "miss"

        # The classification was cached by fingerprint for the next SKU.
        cached = db.scalars(select(EntityTriage).where(EntityTriage.store_id == store_id)).all()
        assert len(cached) == 1
        assert cached[0].fingerprint


def test_second_sku_of_the_same_widget_is_a_cache_hit(wired_app, migrated_instance):
    engine = migrated_instance.engine
    store_id, user_id = _bootstrap(TestClient(wired_app), engine, "tier2-cache@app.example")

    gateway = CountingGateway(StubModelGateway())

    # First SKU — a cache miss, one gateway call, one escalation event.
    orig_1 = f'<p class="prose">Throw one.</p>{WIDGET.format(pid="111111")}'
    with build_sessionmaker(engine)() as db:
        out1 = escalate_and_classify(
            db,
            store_id=store_id,
            original_body=orig_1,
            candidate_body=DROPPED,
            verdict=judge_tier1(orig_1, DROPPED),
            gateway=gateway,
            user_id=user_id,
        )
        db.commit()
    assert out1.escalations == 1
    assert gateway.calls == 1

    # Second SKU — same widget shape, different product id → same fingerprint → NO new call.
    orig_2 = f'<p class="prose">Throw two.</p>{WIDGET.format(pid="222222")}'
    with build_sessionmaker(engine)() as db:
        out2 = escalate_and_classify(
            db,
            store_id=store_id,
            original_body=orig_2,
            candidate_body=DROPPED,
            verdict=judge_tier1(orig_2, DROPPED),
            gateway=gateway,
            user_id=user_id,
        )
        db.commit()
    assert out2.escalations == 0
    assert out2.cache_hits == 1
    assert gateway.calls == 1  # unchanged — the whole point of the fingerprint cache
    # Tier 2 still ran and still protected the (still-lost) widget.
    assert out2.verdict.tier_reached == 2
    assert out2.verdict.outcome == "hard_fail"

    with build_sessionmaker(engine)() as db:
        # Exactly one escalation was ever metered across both SKUs.
        n_events = db.scalar(
            select(func.count()).select_from(UsageEvent).where(UsageEvent.store_id == store_id)
        )
        assert n_events == 1
        n_cached = db.scalar(
            select(func.count()).select_from(EntityTriage).where(EntityTriage.store_id == store_id)
        )
        assert n_cached == 1


def test_confident_harmless_model_still_cannot_pass_a_hard_fail(wired_app, migrated_instance):
    """The veto invariant over the real path: a model that says 'harmless' cannot unprotect."""
    engine = migrated_instance.engine
    store_id, user_id = _bootstrap(TestClient(wired_app), engine, "tier2-veto@app.example")

    verdict = judge_tier1(ORIGINAL, DROPPED)
    assert verdict.blocks_publish

    with build_sessionmaker(engine)() as db:
        outcome = escalate_and_classify(
            db,
            store_id=store_id,
            original_body=ORIGINAL,
            candidate_body=DROPPED,
            verdict=verdict,
            gateway=HarmlessJsonGateway(),
            user_id=user_id,
        )
        db.commit()

    # The model was confident and said "not load-bearing" — the page is still blocked.
    assert outcome.classifications[0].confident is True
    assert outcome.classifications[0].load_bearing is False
    assert outcome.verdict.outcome == "hard_fail"
    assert outcome.verdict.tier_reached == 2
