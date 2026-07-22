# 0010 — A credit pre-buy lifts the cap window it was bought in

| | |
|---|---|
| **Status** | **proposed** — implemented on `feat/77-meter-caps-credits`, awaiting Ry's ruling |
| **Date** | 2026-07-21 |
| **Deciders** | Ry |

## Context

Spec 01 §12.4 predicts a cap breach before a bulk run and offers three doors, of which
**pre-buy at 25% off is the CTA** — the door that is supposed to *unblock* the run
(summary 01 Q38: *"this run needs 1,800 more credits than your cap allows — buy them now at
25% off"*). Planning 05 §6 states the other half just as firmly: **caps are the user's
accident brake and must never be modeled as revenue ceilings.**

M6 unit 3 shipped both halves separately and they did not meet. The door's headline said
*"Pre-buy $0.02 of credit for $0.01 (25% off) and run all 4 pages now"*, but nothing in the
publish path read the credit balance: the worker's per-page check compared
`cap − metered_spend` only, and `purchase` was deliberately excluded from metered spend
("a purchase is not spend, it is funding"). The unit's independent verification measured the
consequence end to end — cap with room for 2 of 4 pages, breach predicted, the quoted credit
bought in full through the real checkout-and-webhook path, and then: the same breach
predicted, the same halt at 2 of 4, the remaining 2 handed back. **The merchant paid and
nothing changed.** Two quantities were being equated by the copy and by nothing else: the
door quoted a *cap shortfall* and sold it as a *credit* amount.

## Decision

**The cap brakes spend the merchant has not already paid for.** Credit purchased inside a cap
window raises that window's ceiling by exactly the amount purchased:

```
headroom = max(0, cap + funded − spent)
```

`funded` is the sum of `purchase` ledger rows created inside the window; `spent` is unchanged
(net `meter_debit` + `rebate`), so *"spent today"* remains the amount actually published rather
than a figure netted against a payment. Both the forecast and the worker's per-page check read
this one headroom, so a breach is still predicted with the same number the meter bills, and the
credit the pre-buy door quotes (`forecast − headroom`) is now the same quantity as the credit
that closes it.

## Alternatives considered

| Option | Why not |
|---|---|
| Reword the door to say a pre-buy does not lift the cap | Honest, but it makes the CTA at the payment wall a purchase that unblocks nothing — the merchant's only real door becomes "go raise your own cap", which is not the product spec 01 §12.4 describes. |
| Have the enforcement path spend against `balance_micros` directly | Double-counts: a debit reduces the balance *and* consumes cap headroom, so a merchant who pre-buys exactly the shortfall is still halted at the same page. Measured — this is the shape the failing behaviour already had. |
| Have a pre-buy write a cap increase | The cap is the merchant's number. Editing it behind them destroys the one setting they own, and it survives the run that occasioned it. |
| Net purchases out of `metered_spend_micros` (one-line version of this decision) | Same arithmetic, but it makes the usage dashboard understate what was published — "spent today" would drop when a payment landed. The funding belongs on the ceiling, not on the spend. |

## Consequences

**What this buys us.** The pre-buy door delivers the run it promises, and that is now pinned by
a test that pays and then asserts the run (`test_the_pre_buy_door_delivers_the_run_it_promises`);
removing the funding term fails it three ways. The shortfall and the credit are one quantity, so
the number the UI quotes is the number that clears the wall.

**What it costs us.** Funding is counted in the window it was bought in. Credit bought today
lifts today's daily ceiling and this month's monthly ceiling; tomorrow the daily brake is back at
the merchant's own number, and any unspent credit remains theirs (it is balance, and every later
debit draws it down — credits never expire). A merchant who pre-buys and then does *not* run has
a raised ceiling for the rest of that window, which other spend could use. That is stated in
`CapStatus` rather than hidden, and it is the correct direction: they paid for it. The
window-scoping itself is **measured, not merely asserted in prose** —
`test_pre_bought_credit_funds_only_the_window_it_was_bought_in` shows a purchase funding neither a
later day nor a later month, and fails if the window predicates are removed from
`purchased_credit_micros` (which would make one pre-buy a permanent raise of every future cap).

**What it makes harder to change later.** Any surface that shows a cap and a spend must now also
show the funding, or `cap − spent` will be read as headroom and be wrong. Both surfaces that do
(`GET …/billing/usage`, `GET …/bulk-runs/{id}/forecast`) carry it. A future move to store-local
billing periods, or to credit that is scoped to a specific run, changes what "the window" means
and lands here.

## Revisit when

A merchant pre-buys credit and is then braked the next day by a daily cap they thought they had
already paid past — the window-scoping is the part of this most likely to surprise someone. Also
revisit if credits are ever sold against a specific run rather than against a store, at which
point the funding term stops being a window sum.
