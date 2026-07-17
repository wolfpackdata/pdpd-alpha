# Success Metrics

> **Status:** **written** — v1.0.0 planning batch, 2026-07-16. The internal metric set is
> ruled (summary 06 D4); the single-metric proposal is Claude's, under that ruling's explicit
> delegation, and is marked as such.
> **Built from:** [summary 01 §4.11](../pre-planning/summaries/01-vision-and-core-concept.md#411-metrics--roi--in-scope-from-day-one) ·
> [summary 06 D4](../pre-planning/summaries/06-build1-gating-rulings.md).

## Purpose

What we measure to know pdpd works — for the merchant and for us. pdpd's own product
measures PDP performance, so the bar for our internal metrics is high: legible at a glance,
real-time, no heavy statistics.

**Vocabulary note:** in every metric below, an "edited" or "published" SKU means a SKU whose
change went live **through pdpd** — a verified publish (paid push, or a free-tier
containment-verified paste). Un-verified free-tier copies stay draft PDPs and count nowhere.

## 1. The ruled internal metric set (summary 06 D4)

pdpd tracks, for itself:

| # | Metric | Definition & source |
|---|---|---|
| 1 | **# of stores signed up** | Count of stores with a verified connection (the mandatory front door), by tier. Source: accounts DB. |
| 2 | **Total # of published PDPs** | Cumulative count of PDP versions that went live through pdpd (paid pushes + verified free pastes). Same event that drives version history; on paid bulk it is the meter. Source: version store. |
| 3 | **Average logins per day** | Mean daily logins across active users (desktop + mobile sessions counted alike). Source: auth events. |
| 4 | **Total revenue through SKUs pdpd has published** | Sum of platform-reported revenue on the tracked SKUs whose live version is pdpd-published, over a stated window. pdpd is not the system of record — this is read from the platform's own reports. Source: metrics ingestion. |
| 5 | **Average % change of published PDPs, before vs. after, 90-day window** | For each published PDP: platform KPIs for 90 days after the publish vs. the pre-edit baseline window; averaged across the population. The product's thesis, measured. Source: baseline + metrics events. |
| 6 | **Average user session length** | Mean session duration in the desktop app (mobile sessions reported separately — a viewer's session shape is different by design). Source: app telemetry. |

**[ASSUMPTION — reporting mechanics]:** each is computable from data v1.0.0 already stores
(auth events, version store, metrics ingestion); an internal dashboard is a query away and
is *not* a build-1 UI deliverable.

## 2. The single metric that says v1.0.0 is working — proposal

**Ruled (Ry confirmed 2026-07-17): metric 2 — total # of published PDPs**
(watched as a weekly rate, not just a cumulative count).

Why this one:

- **It is the only metric every part of the product must cooperate to move.** A publish
  through pdpd means: a store connected (1), a user logged in and editing (3, 6), the loop
  completed, the judge passed, and trust extended to the live store. It cannot be inflated
  by signups that never activate or sessions that never ship anything.
- **It is the paid meter and the trust event at once** — the same unit that bills is the
  unit that proves adoption. Revenue follows it mechanically.
- **The failure it detects is the one that matters:** people trying pdpd but not letting it
  touch their store — which is precisely the fear problem the product exists to beat.

**The guard metric is 5** (average Δ% over 90 days): publish volume without positive Δ% is
volume without value, and metric 5 is what keeps metric 2 honest. Secondary guard:
per-store publish distribution — one whale bursting a million pages (a real and welcome
event) must not read as broad adoption; report median publishes per active store alongside
the total. **[ASSUMPTION]**

## 3. Merchant-side outcome metrics (the product surface)

These are the product's own reporting, ruled in summary 01 §4.11/R2/R8 and the metrics
sketch; listed here because they double as our value evidence:

- Per published SKU: revenue, units, traffic (+ conversion and top-5 platform KPIs on paid),
  trailing 30/90/365 (30 only on free), **Δ% vs. the pre-edit baseline** — free for the
  pages they worked; the point of the free tier.
- Tracked population: free = SKUs sold in trailing 30 days; paid = trailing 2 years; every
  pdpd-published SKU always tracked.
- Fidelity requirement: numbers match the platform's own reports exactly.
- Time saved is **not** claimed in v1.0.0 reporting — the 3× multiplier is an estimate until
  measured (§4).

## 4. Instrumentation debts the metrics create

- **The 3× multiplier loop (Q46):** hours-in-tool vs. pages published must be collectable
  from day one, so the ROI calculator's central claim graduates from estimate to
  observation once a working prototype exists (deferred measurement, ruled R7).
- **Baselines start at first edit, every tier** — a missed baseline is gone forever.
- **The metrics event model must keep the paid KPI list cheap to change** — the exact list
  is a post-build-1 experiment by Ry's call.
- **Judge escalation rate and cost-per-page-judged** are NFR watch-metrics
  ([planning 01 §5](01-product-requirements.md)), reported alongside the business set —
  if the tier-1 ladder escalates too often, the unit economics break silently.

## 5. Business-health framing (how to read the set)

- **Activation:** 1 → 2 (stores that connect and then publish). The gap between them is the
  fear problem, quantified.
- **Engagement / the annuity:** 3 and 6, plus recurring publishes per store after the first
  burst — the retention question (summary 01 §10.10/Q47) made observable: does publishing
  continue the month after a catalog is clean?
- **Value:** 4 and 5 — the numbers a merchant shows their boss, aggregated across ours.
- **Expansion signals** **[ASSUMPTION — worth logging, not dashboards]:** free→trial pulls,
  trial→paid conversions, add-on attach rate, credit pre-buys, downgrades that later
  re-upgrade.

## Open questions

- [x] ~~Ratify the single-metric proposal (§2) and its guard pairing.~~ **Confirmed 2026-07-17.**
- [ ] The exact paid KPI list — post-build-1 by Ry's explicit call (*"I won't know until I
  experiment"*).
