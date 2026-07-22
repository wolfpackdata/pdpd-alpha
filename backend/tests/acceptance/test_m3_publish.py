"""THE M3 acceptance test — the milestone lens (spec 01 §6/§7/§8; design 04 §B5; issue #44).

Milestone 3 seen through one end-to-end run on the product's own isolation seam (a fresh
per-instance Postgres in a throwaway data dir — the "test instance" of spec 07), driving the real
app over HTTP against the **mock** Shopify adapter and the deterministic model-gateway **stub**.
No network egress exists anywhere in this file.

Both publish paths, in the order a merchant meets them:

    fresh test instance + one pinned mock storefront
      → the §8 mapping precondition            → publish blocked, routed to the mapping screen
      → PAID: write consent (D-013)            → 402 before it, granted once, then
        edit → safety check passes → publish   → read-back verified → a `pdpd_push` version with
                                                 the predecessor closed and the diff on file
      → PAID: a hazard edit                    → hard fail → BLOCKED (the deterministic veto)
                                                 → and the typed per-product override publishes it
      → PAID: the platform mangles the write   → read-back fails → AUTO-REVERT, nothing committed
      → FREE: clipboard hand-off               → the platform-format package, findings first
        → simulated paste onto the mock's
          public page → "now check"            → a `verified_paste` version
      → FREE: a bad paste → "now check"        → honest failure, nothing reaches history

Plus the judge-cost claim the whole economic story rests on: **every clean page in this batch is
decided by tier 1 alone — zero model-gateway calls.** A CountingGateway wraps the stub and the
count is asserted, not assumed.
"""

from __future__ import annotations

import uuid
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import set_store_tier
from pdpd.adapters.normalized import MappedFieldWrite, PdpField
from pdpd.adapters.shopify import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.db.models.catalog import FieldMapping, Pdp
from pdpd.db.models.editing import WipState
from pdpd.db.models.identity import User
from pdpd.db.models.judge import JudgeReport
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash
from pdpd.seams.model_gateway import StubModelGateway

pytestmark = pytest.mark.acceptance

# Fixture products on the DEFAULT theme template (the odd-numbered fixtures; the even ones
# carry the "pagefly" variant). The paid path needs a page whose body pdpd can write through, so
# a page-builder variant here would produce a builder refusal instead of the behavior under test.
PAID_GID = "gid://shopify/Product/1001"
HAZARD_GID = "gid://shopify/Product/1003"
MANGLE_GID = "gid://shopify/Product/1007"
FREE_GID = "gid://shopify/Product/1005"
FREE_BAD_GID = "gid://shopify/Product/1009"


class CountingGateway:
    """The deterministic stub, wrapped so the acceptance run can count real model calls."""

    def __init__(self) -> None:
        self._inner = StubModelGateway()
        self.calls = 0

    def complete(self, prompt: str, *, system: str | None = None):
        self.calls += 1
        return self._inner.complete(prompt, system=system)


class Storefront:
    """One pinned mock storefront both routers read and write, swappable mid-run.

    ``build_adapter`` mints a fresh adapter (and fresh fixture state) per call — correct in
    production, wrong for an acceptance run where a merchant's own paste has to still be there
    when pdpd goes to check it. Pinning one transport makes every route in the run see the same
    single storefront, which is what a merchant actually has.
    """

    def __init__(self) -> None:
        self.transport = MockShopifyTransport()

    def build(self, platform: str, *, budget=None):
        assert platform == "shopify"
        return MockShopifyAdapter(budget, transport=self.transport)

    def adapter(self) -> MockShopifyAdapter:
        return MockShopifyAdapter(transport=self.transport)

    def set_mangling(self) -> None:
        """Turn on the D-014 knob: the platform silently alters what pdpd wrote."""
        self.transport = MockShopifyTransport(mangle=True)


def _pin(monkeypatch, storefront: Storefront) -> None:
    for module in ("publish", "free_publish"):
        monkeypatch.setattr(f"pdpd.app.routers.{module}.build_adapter", storefront.build)


def _signup(client: TestClient, email: str) -> str:
    r = client.post("/auth/signup", json={"email": email, "password": "hunter2pw"})
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def _connect(client: TestClient, csrf: str, engine=None) -> str:
    r = client.post(
        "/connect/read",
        json={
            "platform": "shopify",
            "consenting_email": STORE_ACCOUNT_EMAIL,
            "granted_scopes": ["read_products"],
            "shop_domain": "fixture-parts.myshopify.com",
            "public_base_url": "https://fixture-parts.example.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    store_id = r.json()["store_id"]
    # A store is born on **free** (issue #87), and free neither publishes to the platform nor runs
    # bulk. This flow is a paid merchant's, so it buys the tier here — one line, stated, rather
    # than a store that was quietly never free.
    if engine is not None:
        set_store_tier(engine, store_id, "tier_3")
    return store_id


def _seed_pdp(engine, store_id: str, storefront: Storefront, gid: str, candidate: str) -> str:
    """Seed one PDP whose baseline **is** the live description, plus the merchant's WIP option.

    Baseline == live is the honest starting state: it is what a page looks like right after
    ingestion, and it is what keeps the your-page-changed check measuring a real change rather
    than a seeding artefact.
    """
    product = storefront.adapter().read_product(gid)
    live = product.description_html or ""
    sid = uuid.UUID(store_id)
    with build_sessionmaker(engine)() as db:
        user_id = db.scalar(select(User.id))
        pdp = Pdp(store_id=sid, platform_product_id=gid, url=product.identifiers.url)
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": live}),
                fields={"description": live},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        db.add(
            WipState(
                store_id=sid,
                pdp_id=pdp.id,
                user_id=user_id,
                current_fields={"description": candidate},
                undo_stack=[],
            )
        )
        db.commit()
        return str(pdp.id)


def _map_description(engine, store_id: str) -> None:
    with build_sessionmaker(engine)() as db:
        db.add(
            FieldMapping(
                store_id=uuid.UUID(store_id),
                pdp_field="description",
                platform_address="descriptionHtml",
            )
        )
        db.commit()


def _clean_rewrite(gid: str, storefront: Storefront) -> str:
    """A rewrite that changes the prose and nothing load-bearing — the tier-1-pass shape."""
    live = storefront.adapter().read_product(gid).description_html or ""
    return live.replace("fits a wide range of vehicles", "fits a genuinely wide range of vehicles")


# The free path's assertions only mean something at a realistic description length. The catalogue
# fixtures run ~125 characters, and at that length a one-phrase edit lands just under the
# containment threshold by accident — so a "bad paste fails" assertion passes on fixture length
# rather than on behaviour, and the round-1 false-success defect hid underneath it. This lengthens
# the live description to what a real merchant's looks like before the free path is exercised.
_REALISTIC_TAIL = (
    "<p>The housing is machined from 6061-T6 billet rather than cast, which is why it can be "
    "run without the heat shield that cast units need in tight engine bays. The bearing is a "
    "sealed double-row unit rated to 40,000 hours, and the seal is a double-lip nitrile that "
    "tolerates the brake dust and road salt a wheel well actually sees. Torque the mounting "
    "bolts to 45 Nm in a cross pattern and re-check them after the first 100 miles, because the "
    "gasket takes a set. The connector is keyed and will only seat one way; if it does not drop "
    "in with light thumb pressure, it is the wrong orientation and forcing it will break the "
    "locking tab. Fitment is listed by year and trim on the compatibility tab.</p>"
)


def _lengthen(storefront: Storefront, gid: str) -> str:
    """Give a product a realistic-length live description, written the way a merchant would."""
    live = storefront.adapter().read_product(gid).description_html or ""
    body = live + _REALISTIC_TAIL
    storefront.adapter().write_fields(
        gid,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION, platform_address="descriptionHtml", value=body
            ),
        ),
    )
    return body


def _versions(engine, pdp_id: str) -> list[PdpVersion]:
    with build_sessionmaker(engine)() as db:
        return list(
            db.scalars(
                select(PdpVersion)
                .where(PdpVersion.pdp_id == uuid.UUID(pdp_id))
                .order_by(PdpVersion.live_from.asc())
            )
        )


def test_m3_acceptance_flow(wired_app, migrated_instance, monkeypatch):
    engine = migrated_instance.engine
    storefront = Storefront()
    _pin(monkeypatch, storefront)
    gateway = CountingGateway()
    wired_app.state.seams = replace(migrated_instance.seams, model=gateway)
    client = TestClient(wired_app)

    # --- the instance under test IS a fresh test instance (spec 07 seam) ----------------------
    health = client.get("/health").json()
    assert health["instance"]["is_production_default"] is False
    assert health["database"]["connected"] is True

    csrf = _signup(client, "m3-publish@app.example")
    store_id = _connect(client, csrf, engine)

    paid_pdp = _seed_pdp(
        engine, store_id, storefront, PAID_GID, _clean_rewrite(PAID_GID, storefront)
    )

    # === the §8 precondition: no mapping, no publish ==========================================
    pre = client.get(f"/stores/{store_id}/publish/preflight").json()
    assert pre["can_publish"] is False and pre["description_mapped"] is False
    assert pre["mapping_path"].endswith("/field-mappings")  # the block routes to the fix

    _map_description(engine, store_id)
    pre = client.get(f"/stores/{store_id}/publish/preflight").json()
    assert pre["can_publish"] is True
    assert pre["write_consent_granted"] is False  # mapped, but not yet authorized to write

    # === PAID: write consent (D-013) ==========================================================
    blocked = client.post(
        f"/stores/{store_id}/publish/pdps/{paid_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert blocked.status_code == 402  # the write-authorization moment, not an error
    assert blocked.json()["detail"]["reason"] == "write_consent_required"

    granted = client.post(
        f"/stores/{store_id}/publish/consent",
        json={"consenting_email": STORE_ACCOUNT_EMAIL, "granted_scopes": ["write_products"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert granted.status_code == 201, granted.text
    assert granted.json()["scope"] == "write"

    # === PAID: safety check passes → publish → read-back → the version row ====================
    calls_before_clean = gateway.calls
    published = client.post(
        f"/stores/{store_id}/publish/pdps/{paid_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert published.status_code == 200, published.text
    body = published.json()
    assert body["status"] == "published"
    assert body["judge_outcome"] == "pass"
    assert body["report"]["outcome"] == "pass"
    assert body["diff_ref"] is not None  # the diff is filed, not just described
    assert body["snapshot_ref"] is not None  # the pre-read whole page was snapshotted

    versions = _versions(engine, paid_pdp)
    assert [v.kind for v in versions] == ["baseline", "published"]
    live_version = versions[-1]
    assert live_version.provenance == "pdpd_push"
    assert live_version.live_until is None
    assert versions[0].live_until is not None  # predecessor closed — the temporal chain holds
    assert live_version.judge_report_ref is not None

    # The write actually landed on the pinned storefront (read-back was real, not simulated).
    live_now = storefront.adapter().read_product(PAID_GID).description_html or ""
    assert "genuinely wide range" in live_now

    # === PAID: a hazard edit is BLOCKED — the deterministic veto ==============================
    hazard_live = storefront.adapter().read_product(HAZARD_GID).description_html or ""
    # Give the live page a review widget, then propose a rewrite that drops it.
    hazard_baseline = (
        '<script src="https://cdn.judge.me/widget.js"></script>'
        '<div class="jdgm-widget"></div>' + hazard_live
    )
    storefront.adapter().write_fields(
        HAZARD_GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value=hazard_baseline,
            ),
        ),
    )
    hazard_pdp = _seed_pdp(engine, store_id, storefront, HAZARD_GID, hazard_live)

    blocked = client.post(
        f"/stores/{store_id}/publish/pdps/{hazard_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert blocked.status_code == 409, blocked.text
    hb = blocked.json()
    assert hb["status"] == "judge_blocked"
    assert hb["report"]["outcome"] == "hard_fail"
    assert hb["report"]["allow_publish_anyway"] is True  # per-product, typed, never bulk
    # The merchant is told the business consequence, grouped by cause.
    assert hb["report"]["groups"], "a blocked publish must name what it found"
    assert any("script" in g["consequence"].lower() for g in hb["report"]["groups"])
    # Nothing was written: the live page still carries the widget.
    assert "judge.me/widget.js" in (
        storefront.adapter().read_product(HAZARD_GID).description_html or ""
    )
    assert [v.kind for v in _versions(engine, hazard_pdp)] == ["baseline"]

    # ...and the typed per-product override is the one way through it.
    overridden = client.post(
        f"/stores/{store_id}/publish/pdps/{hazard_pdp}",
        json={
            "override": {
                "reason": "widget moved to the theme",
                "typed_confirmation": "PUBLISH ANYWAY",
            }
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert overridden.status_code == 200, overridden.text
    assert overridden.json()["status"] == "published"
    # The override never rewrites the finding — the record keeps the hard fail.
    with build_sessionmaker(engine)() as db:
        version = db.get(PdpVersion, uuid.UUID(overridden.json()["version_id"]))
        report = db.get(JudgeReport, version.judge_report_ref)
        assert report.outcome == "hard_fail"
        assert len(report.overrides) == 1

    # === PAID: the platform mangles the write → AUTO-REVERT ===================================
    mangle_candidate = (
        "<p>Intro sentence that stays intact.</p>"
        "<ul><li>DISTINCTIVE-TAIL-MARKER preserved in the rewrite</li></ul>"
    )
    mangle_pdp = _seed_pdp(engine, store_id, storefront, MANGLE_GID, mangle_candidate)
    mangle_live_before = storefront.adapter().read_product(MANGLE_GID).description_html or ""
    storefront.set_mangling()  # D-014: the platform silently alters what pdpd wrote

    reverted = client.post(
        f"/stores/{store_id}/publish/pdps/{mangle_pdp}", headers={"X-CSRF-Token": csrf}
    )
    assert reverted.status_code == 409, reverted.text
    rb = reverted.json()
    assert rb["status"] == "auto_reverted" and rb["reverted"] is True
    assert "Your live site is untouched" in rb["message"]  # the two-register safety copy
    assert [v.kind for v in _versions(engine, mangle_pdp)] == ["baseline"]  # nothing committed
    assert (
        storefront.adapter().read_product(MANGLE_GID).description_html or ""
    ) == mangle_live_before  # restored to the pre-read original

    storefront.transport = MockShopifyTransport()  # back to an honest platform for the free path

    # === the judge-cost claim: the clean pages cost ZERO model calls ==========================
    # Everything above that passed cleanly was decided by tier 1 alone. This is the economics of
    # running the safety check on 100% of pages — assert it, never assume it.
    assert gateway.calls == calls_before_clean, (
        f"clean pages escalated to the model tier {gateway.calls - calls_before_clean} time(s)"
    )
    with build_sessionmaker(engine)() as db:
        clean_report = db.get(JudgeReport, uuid.UUID(str(live_version.judge_report_ref)))
        assert clean_report.tier_reached == 1
        assert clean_report.outcome == "pass"

    # === FREE: the clipboard hand-off =========================================================
    # Realistic length first — see `_lengthen`: at fixture length the free path's assertions
    # measure the fixture, not the behaviour.
    free_live = _lengthen(storefront, FREE_GID)
    free_candidate = free_live.replace(
        "fits a wide range of vehicles", "fits a genuinely wide range of vehicles"
    )
    assert free_candidate != free_live and len(free_live) > 700
    free_pdp = _seed_pdp(engine, store_id, storefront, FREE_GID, free_candidate)

    clip = client.post(
        f"/stores/{store_id}/free-publish/pdps/{free_pdp}/clipboard",
        headers={"X-CSRF-Token": csrf},
    )
    assert clip.status_code == 200, clip.text
    cb = clip.json()
    # Findings first, as a warning — the free path never gates (pdpd isn't the one publishing).
    assert cb["blocks"] is False
    assert cb["report"]["outcome"] == "pass"
    # The package is the platform's format, carrying everything the safety check protects.
    assert cb["clipboard"]["format"] == "html_source"
    assert cb["clipboard"]["mime"] == "text/plain"
    assert cb["clipboard"]["content"] == free_candidate
    assert cb["clipboard"]["lossless"] is True
    assert "Shopify admin" in " ".join(cb["clipboard"]["instructions"])
    # The greyed-preview moment and its two buttons.
    assert cb["headline"].startswith("Description copied to clipboard")
    assert cb["keep_working_label"] == "Keep working on this option"
    assert cb["check_label"] == "I pasted and launched, now check"

    # The merchant pastes it into their own admin — pdpd is not in this step at all.
    storefront.adapter().write_fields(
        FREE_GID,
        (
            MappedFieldWrite(
                field=PdpField.DESCRIPTION,
                platform_address="descriptionHtml",
                value=cb["clipboard"]["content"],
            ),
        ),
    )

    # "I pasted and launched, now check" → containment against the public page.
    checked = client.post(
        f"/stores/{store_id}/free-publish/pdps/{free_pdp}/check", headers={"X-CSRF-Token": csrf}
    )
    assert checked.status_code == 200, checked.text
    ck = checked.json()
    assert ck["status"] == "verified" and ck["verified"] is True

    free_versions = _versions(engine, free_pdp)
    assert [v.kind for v in free_versions] == ["baseline", "published"]
    pasted = free_versions[-1]
    assert pasted.provenance == "verified_paste"  # the only way a free version reaches history
    assert pasted.live_until is None and free_versions[0].live_until is not None
    assert pasted.diff_ref is not None

    # === FREE: a repeat check is not a repeat publish =========================================
    # Asking "did it land?" twice must answer, not append a second published row and bill a
    # second publish. Checked here rather than in isolation because the duplicate only shows up
    # against a version that really did commit.
    again = client.post(
        f"/stores/{store_id}/free-publish/pdps/{free_pdp}/check", headers={"X-CSRF-Token": csrf}
    )
    assert again.status_code == 200, again.text
    ag = again.json()
    assert ag["status"] == "already_published"
    assert ag["verified"] is False  # nothing new was recorded...
    assert ag["settled"] is True  # ...but the merchant's change is live and on record
    assert [v.kind for v in _versions(engine, free_pdp)] == ["baseline", "published"]

    # === FREE: a bad paste fails honestly, and history stays clean ============================
    # The load-bearing free-path assertion. At a realistic description length a small edit is a
    # rounding error to whole-value containment — an untouched page still "contains" ~95% of the
    # candidate — so this only holds if verification measures the merchant's *delta*.
    bad_live = _lengthen(storefront, FREE_BAD_GID)
    bad_candidate = bad_live.replace(
        "fits a wide range of vehicles", "fits a genuinely wide range of vehicles"
    )
    assert bad_candidate != bad_live and len(bad_live) > 700
    bad_pdp = _seed_pdp(engine, store_id, storefront, FREE_BAD_GID, bad_candidate)
    client.post(
        f"/stores/{store_id}/free-publish/pdps/{bad_pdp}/clipboard",
        headers={"X-CSRF-Token": csrf},
    )
    # The merchant pastes into the wrong product (or not at all) — the live page never changes.
    bad_check = client.post(
        f"/stores/{store_id}/free-publish/pdps/{bad_pdp}/check", headers={"X-CSRF-Token": csrf}
    )
    assert bad_check.status_code == 200, bad_check.text
    bc = bad_check.json()
    assert bc["status"] == "not_found_on_page"
    assert bc["verified"] is False and bc["version_id"] is None
    assert "couldn't find the new description" in bc["message"]
    assert "Nothing has been recorded" in bc["message"]  # honest, and it names the consequence
    assert [v.kind for v in _versions(engine, bad_pdp)] == ["baseline"]

    # === merchant-native copy, across every surface this run produced =========================
    surfaces = [
        body["message"],
        hb["report"]["headline"],
        rb["message"],
        cb["headline"],
        *cb["clipboard"]["instructions"],
        ck["message"],
        ag["message"],
        bc["message"],
    ]
    for text in surfaces:
        low = text.lower()
        for banned in ("judge", "agent", "commit", "deploy"):
            assert banned not in low, f"{banned!r} leaked into merchant copy: {text!r}"
