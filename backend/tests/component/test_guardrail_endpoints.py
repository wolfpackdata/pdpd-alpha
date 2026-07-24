"""Component: the anti-abuse guardrails on a live endpoint (spec 01 §19, spec 06 §5).

Driven over real HTTP against a real cluster. Two promises, each a route call:

* **No honest human hits one.** Under the shipped defaults a burst of ordinary bulk-open attempts
  is never paused — the guardrail sits far above a person's minute.
* **When one does trip it is honest.** Past the threshold the route answers **429** with the
  fair-use *pause* code, a ``Retry-After`` header, and a payload carrying **no** money field a
  client could mistake for the merchant's own spend cap. The guardrail runs *ahead of* the
  handler, so it pauses the request before any work — which is exactly why the tripped call below
  never reaches the 404 the un-tripped one does.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pdpd.billing.pricing import TIER_3
from pdpd.db.models.identity import Store, StoreUser, User
from pdpd.guardrails.config import BULK_RUN_OPEN, GuardrailConfig, GuardrailRule
from pdpd.guardrails.limiter import FAIR_USE_PAUSE, FairUseLimiter

pytestmark = pytest.mark.component

_BOGUS_ACTION = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def store_admin(wired_app, db_session):
    """An admin on a **paid** store — bulk-run-open is reachable, so the guardrail in front of it
    is what this file exercises rather than the entitlement gate."""
    client = TestClient(wired_app)
    r = client.post(
        "/auth/signup", json={"email": "guard-admin@example.com", "password": "hunter2pw"}
    )
    assert r.status_code == 201, r.text
    csrf = r.json()["csrf_token"]
    admin = db_session.scalar(select(User).where(User.email == "guard-admin@example.com"))
    store = Store(account_id=admin.account_id, platform="shopify", name="Guard Store", tier=TIER_3)
    db_session.add(store)
    db_session.flush()
    db_session.add(StoreUser(store_id=store.id, user_id=admin.id, role="admin"))
    db_session.commit()
    return client, csrf, str(store.id)


def _open_run(client, csrf, store_id):
    return client.post(
        f"/stores/{store_id}/bulk-runs",
        json={"saved_bulk_action_id": _BOGUS_ACTION},
        headers={"X-CSRF-Token": csrf},
    )


def test_a_burst_of_ordinary_opens_is_never_paused(store_admin):
    """Under the shipped defaults, a handful of opens a second is not abuse — none is paused.

    They 404 on the bogus action id (the guardrail passes, the handler then finds no action), and
    **that is the point**: not one is a 429. **Counterfactual:** drop the default limit to 1 and the
    second call here becomes a 429 — the assertion that no honest burst trips is what fails.
    """
    client, csrf, store_id = store_admin
    for _ in range(8):
        resp = _open_run(client, csrf, store_id)
        assert resp.status_code != 429, resp.text
        assert resp.status_code == 404  # the guardrail let it through to the handler


def test_past_the_threshold_the_route_pauses_honestly(wired_app, store_admin):
    """With the guardrail set to a limit of 1, the second open in the window is paused — 429, the
    fair-use pause code, a ``Retry-After`` header, and no cap/spend field.

    **Counterfactual:** remove the ``require_fair_use`` dependency from ``open_run`` and the second
    call 404s like the first — no pause, and this fails on the status code.
    """
    client, csrf, store_id = store_admin
    # Tighten this instance's guardrail to trip on the second open (the mechanism is real; the
    # number is a test knob — production ships the generous default).
    wired_app.state.guardrails = FairUseLimiter(
        GuardrailConfig(
            rules={BULK_RUN_OPEN: GuardrailRule(limit=1, window_seconds=60, scope="store")}
        )
    )

    first = _open_run(client, csrf, store_id)
    assert first.status_code == 404, first.text  # the one allowed open reached the handler

    paused = _open_run(client, csrf, store_id)
    assert paused.status_code == 429, paused.text
    assert paused.headers.get("Retry-After")
    detail = paused.json()["detail"]
    assert detail["error"] == FAIR_USE_PAUSE
    assert detail["guardrail"] == BULK_RUN_OPEN
    assert detail["scope"] == "store"
    assert detail["limit"] == 1
    # The honesty line: nothing in the pause looks like the merchant's own spend cap.
    assert not ({"cap", "cap_micros", "spent", "spent_micros", "balance"} & set(detail))


def test_a_non_member_cannot_inflate_a_victim_stores_counter(wired_app, store_admin):
    """Issue #95, the verifier's own reproduction: a **non-member** hitting a victim store's
    bulk-open route is refused *without* touching the store's fair-use counter — so the store's own
    legitimate open still goes through.

    The counter is keyed by the path ``store_id``; before the fix, ``require_fair_use`` counted
    before the membership check, so a stranger could push a victim's counter to the pause threshold
    and stall the victim's real work (a cross-tenant effect on the store boundary). The fix gates
    membership first.

    **Counterfactual (D-025):** drop the ``require_membership`` dependency from ``require_fair_use``
    and the non-member's refused call increments the victim's counter to the limit of 1 — the
    member's own open below then 429s instead of reaching the handler, and this fails.
    """
    client, csrf, store_id = store_admin

    # A second, authenticated user who is NOT a member of the victim store.
    stranger = TestClient(wired_app)
    r = stranger.post(
        "/auth/signup", json={"email": "stranger@example.com", "password": "hunter2pw"}
    )
    assert r.status_code == 201, r.text
    stranger_csrf = r.json()["csrf_token"]

    # Tighten the victim store's guardrail so a single counted event would pause the next open.
    wired_app.state.guardrails = FairUseLimiter(
        GuardrailConfig(
            rules={BULK_RUN_OPEN: GuardrailRule(limit=1, window_seconds=60, scope="store")}
        )
    )

    # The non-member is refused — 403, not 429 — and must not have moved the counter.
    refused = _open_run(stranger, stranger_csrf, store_id)
    assert refused.status_code == 403, refused.text

    # The victim's own (member) open still reaches the handler: the counter was never touched, so
    # this is NOT paused. A 429 here would mean the stranger's refused request had counted.
    member_open = _open_run(client, csrf, store_id)
    assert member_open.status_code == 404, member_open.text
