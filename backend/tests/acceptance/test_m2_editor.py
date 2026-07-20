"""THE M2 acceptance test — the milestone lens (spec 01 §3/§4, design 04 §B, issue #35).

The whole of Milestone 2's *backend* seen through one end-to-end run, on the product's own
isolation seam (a fresh per-instance Postgres in a throwaway data dir — the "test instance" of
spec 07). It proves the chain the editor UI drives, straight through the real app + real Postgres
+ the deterministic model-gateway **stub**:

    fresh test instance + mock adapter
      → connect (read-scope, identity check passes)
      → omnibox URL resolve  → loaded (no-click straight-to-load; the plagiarism gate would
        refuse a page from a store the caller hasn't proven access to)
      → editor load          → the pristine body + the store's ONE stylesheet + both contexts
      → NL turn (stub)       → the WIP is rewritten, rendered in the merchant's CSS, with the
        class-emission bound HELD (a turn that would invent a CSS rule fails; this one applied)
        and every load-bearing entity preserved verbatim (fence-and-mask)
      → undo                 → back to the pristine body
      → save as draft        → a real kind=draft version fork

THE SANDBOX GUARANTEE holds by construction and is proven structurally by the unit sandbox test
(``test_editor_sandbox.py``): no editor route imports or reaches an adapter, so nothing in this
flow can touch a live store. The **frontend** half of the M2 acceptance (carousel / side-by-side
/ mobile-width preview / on-request text diff) runs in the frontend vitest job
(``frontend/src/editor/EditorPage.acceptance.test.tsx``) — those are UI-only behaviors.
"""

from __future__ import annotations

import json
import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.adapters.shopify.fixtures.generate import STORE_ACCOUNT_EMAIL
from pdpd.catalog import css as css_mod
from pdpd.db.models.catalog import Pdp
from pdpd.db.models.versions import PdpVersion
from pdpd.db.session import build_sessionmaker
from pdpd.db.version_store import content_hash

pytestmark = pytest.mark.acceptance

STOREFRONT = "https://fixture-parts.example.com"
PDP_URL = f"{STOREFRONT}/products/nordic-wool-throw"

# A hazard-shaped baseline: a script, a shortcode, an anchor-target div — all must survive edits.
BASELINE_BODY = (
    '<script src="https://cdn.example.com/reviews.js"></script>'
    '<p class="prose">Nordic wool throw — warm, heavy, honest. '
    'See the <a href="#care">care guide</a>.</p>'
    '[size_chart id="7"]'
    '<div class="jdgm-widget"></div>'
    '<div id="care"><p class="prose">Hand wash cold.</p></div>'
)
STYLESHEET = ".prose{color:#111;line-height:1.6}.feature{padding:1rem}.jdgm-widget{display:block}"
_CLASS_RE = re.compile(r'class="([^"]*)"')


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
            # The storefront host the omnibox uses to decide "belongs to this store".
            "public_base_url": STOREFRONT,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 201, r.text
    return r.json()["store_id"]


def _seed_pdp(engine, store_id: str, blobs) -> uuid.UUID:
    """Seed a PDP (indexed at PDP_URL) + its pristine baseline + the store's session stylesheet."""
    with build_sessionmaker(engine)() as db:
        sid = uuid.UUID(store_id)
        pdp = Pdp(store_id=sid, platform_product_id="prod-1", url=PDP_URL, sku="NWT-1")
        db.add(pdp)
        db.flush()
        db.add(
            PdpVersion(
                store_id=sid,
                pdp_id=pdp.id,
                content_hash=content_hash({"description": BASELINE_BODY}),
                fields={"description": BASELINE_BODY},
                kind="baseline",
                provenance="pdpd_push",
            )
        )
        css_mod.ingest_uploaded_css(db, sid, blobs, [STYLESHEET])
        db.commit()
        return pdp.id


def _parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        event = {"event": None, "data": None}
        for line in block.splitlines():
            if line.startswith("event: "):
                event["event"] = line[len("event: ") :]
            elif line.startswith("data: "):
                event["data"] = json.loads(line[len("data: ") :])
        events.append(event)
    return events


def _classes_in(body: str) -> set[str]:
    out: set[str] = set()
    for attr in _CLASS_RE.findall(body):
        out.update(tok for tok in attr.split() if tok)
    return out


def test_m2_acceptance_flow(wired_app, migrated_instance):
    engine = migrated_instance.engine
    client = TestClient(wired_app)

    # --- the instance under test IS a fresh test instance (spec 07 seam) ---------------------
    health = client.get("/health").json()
    assert health["instance"]["is_production_default"] is False  # never the production dir
    assert health["database"]["connected"] is True

    # --- connect + seed a PDP with its pristine baseline and the store stylesheet ------------
    csrf = _signup(client, "m2-editor@app.example")
    store_id = _connect(client, csrf)
    pdp_id = _seed_pdp(engine, store_id, migrated_instance.seams.blobs)

    # --- omnibox URL resolve: no-click straight-to-load --------------------------------------
    resolved = client.get(f"/stores/{store_id}/omnibox/resolve", params={"url": PDP_URL}).json()
    assert resolved["outcome"] == "loaded"
    assert resolved["pdp"]["pdp_id"] == str(pdp_id)  # FACET — the pasted URL loads this PDP

    # And the plagiarism gate refuses a page from a store the caller hasn't proven access to.
    refused = client.get(
        f"/stores/{store_id}/omnibox/resolve",
        params={"url": "https://someone-elses-store.example.com/products/x"},
    ).json()
    assert refused["outcome"] == "refused"

    # --- editor load: the pristine body + exactly one stylesheet + both contexts -------------
    loaded = client.get(f"/stores/{store_id}/editor/pdps/{pdp_id}/load")
    assert loaded.status_code == 200, loaded.text
    lb = loaded.json()
    assert "Nordic wool throw" in lb["body"]
    assert lb["version_kind"] == "baseline"
    # FACET — the store's OWN stylesheet is loaded, and its defined classes are surfaced (the
    # class-emission allowlist the frontend renders the WIP inside).
    defined = set(lb["css"]["defined_classes"])
    assert {"prose", "feature", "jdgm-widget"} <= defined
    assert lb["turn_count"] == 0 and lb["undo_available"] is False

    # --- NL turn over the stub gateway: WIP rewritten, emission bound HELD, hazards preserved -
    turn = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/turn",
        json={"prompt": "make the opening punchier"},
        headers={"X-CSRF-Token": csrf},
    )
    assert turn.status_code == 200
    events = _parse_sse(turn.text)
    kinds = [e["event"] for e in events]
    assert kinds[0] == "accepted" and "delta" in kinds and kinds[-1] == "complete"
    complete = next(e for e in events if e["event"] == "complete")["data"]
    # applied == the emission bound held: a turn that would need a new CSS rule fails instead.
    assert complete["status"] == "applied"
    edited = complete["body"]
    assert edited != lb["body"]
    # Every class the rewritten WIP uses was already available — no invented CSS rule leaked.
    allowed = defined | _classes_in(lb["body"])
    assert _classes_in(edited) <= allowed, _classes_in(edited) - allowed
    # The load-bearing entities survived verbatim (fence-and-mask), no mask sentinel leaked.
    assert '<script src="https://cdn.example.com/reviews.js"></script>' in edited
    assert '[size_chart id="7"]' in edited
    assert "@@PDPD" not in edited
    assert complete["turn_count"] == 1

    # --- undo: back to the pristine body -----------------------------------------------------
    undo = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/undo", headers={"X-CSRF-Token": csrf}
    ).json()
    assert undo["undone"] is True and undo["turn_count"] == 0
    assert undo["body"] == lb["body"]

    # --- a fresh turn, then save as draft: a real kind=draft fork ----------------------------
    client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/turn",
        json={"prompt": "punch it up again"},
        headers={"X-CSRF-Token": csrf},
    )
    draft = client.post(
        f"/stores/{store_id}/editor/pdps/{pdp_id}/draft", headers={"X-CSRF-Token": csrf}
    )
    assert draft.status_code == 200, draft.text
    dj = draft.json()
    assert dj["kind"] == "draft"

    with build_sessionmaker(engine)() as db:
        row = db.scalar(
            select(PdpVersion).where(PdpVersion.pdp_id == pdp_id, PdpVersion.kind == "draft")
        )
        assert row is not None and str(row.id) == dj["version_id"]
