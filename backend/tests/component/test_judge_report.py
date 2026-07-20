"""Component: the judge_report table + persistence round-trip (spec 03 §3, issue #40).

Over a wired app + real Postgres: run the deterministic judge on an original/candidate pair, persist
the verdict as a ``judge_report`` row (outcome + grouped manifest delta), read it back, and append a
typed per-product "publish anyway" override. Proves the ``0009_judge_report`` migration and the
Preservation Report data shape land on a real cluster.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.identity import User
from pdpd.db.models.judge import JudgeReport
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.judge import judge_tier1
from pdpd.stores.judge import persist_verdict, record_override

pytestmark = pytest.mark.component

BASELINE_BODY = (
    '<script src="https://cdn.example.com/reviews.js"></script>'
    '<div class="jdgm-widget"></div>'
    '<p class="prose">Nordic wool throw — warm, heavy, honest.</p>'
)
# A rewrite that drops the Judge.me widget — a hard fail.
HAZARD_BODY = '<p class="prose">Nordic wool throw — warm, heavy, honest, and beautifully made.</p>'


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


def _seed_version(engine, store_id: str) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        sid = uuid.UUID(store_id)
        pdp = Pdp(store_id=sid, platform_product_id="prod-j", url="https://seed.example/p/j")
        db.add(pdp)
        db.flush()
        version = PdpVersion(
            store_id=sid,
            pdp_id=pdp.id,
            content_hash=content_hash({"description": HAZARD_BODY}),
            fields={"description": HAZARD_BODY},
            kind="draft",
            provenance="pdpd_push",
        )
        db.add(version)
        db.commit()
        return version.id


def _user_id(engine, email: str) -> uuid.UUID:
    with build_sessionmaker(engine)() as db:
        return db.scalar(select(User.id).where(User.email == email))


def test_persist_verdict_writes_the_report_row(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "judge-persist@app.example")
    store_id = _connect(c, csrf)
    version_id = _seed_version(migrated_instance.engine, store_id)

    verdict = judge_tier1(BASELINE_BODY, HAZARD_BODY)
    assert verdict.blocks_publish

    with build_sessionmaker(migrated_instance.engine)() as db:
        report = persist_verdict(
            db, store_id=uuid.UUID(store_id), version_id=version_id, verdict=verdict
        )
        db.commit()
        report_id = report.id

    with build_sessionmaker(migrated_instance.engine)() as db:
        row = db.get(JudgeReport, report_id)
        assert row is not None
        assert row.outcome == "hard_fail"
        assert row.tier_reached == 1
        assert row.store_id == uuid.UUID(store_id)
        assert row.version_id == version_id
        # The grouped manifest delta persisted as JSONB and names the lost widget.
        lost = row.manifest_delta["lost"]
        assert any(item["kind"] == "vendor_hook" for item in lost)
        assert any("Judge.me" in item["consequence"] for item in lost)
        assert row.overrides == []


def test_publish_anyway_override_is_typed_attributed_and_logged(wired_app, migrated_instance):
    c = TestClient(wired_app)
    csrf = _signup(c, "judge-override@app.example")
    store_id = _connect(c, csrf)
    version_id = _seed_version(migrated_instance.engine, store_id)
    user_id = _user_id(migrated_instance.engine, "judge-override@app.example")

    verdict = judge_tier1(BASELINE_BODY, HAZARD_BODY)
    with build_sessionmaker(migrated_instance.engine)() as db:
        report = persist_verdict(
            db, store_id=uuid.UUID(store_id), version_id=version_id, verdict=verdict
        )
        db.commit()
        report_id = report.id

    with build_sessionmaker(migrated_instance.engine)() as db:
        record_override(
            db,
            report_id=report_id,
            user_id=user_id,
            reason="the widget was retired last week",
            typed_confirmation="PUBLISH ANYWAY",
        )
        db.commit()

    with build_sessionmaker(migrated_instance.engine)() as db:
        row = db.get(JudgeReport, report_id)
        assert len(row.overrides) == 1
        override = row.overrides[0]
        assert override["by"] == str(user_id)
        assert override["typed_confirmation"] == "PUBLISH ANYWAY"
        assert override["reason"] == "the widget was retired last week"
        assert "at" in override
