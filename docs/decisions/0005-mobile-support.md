# 0005 — Mobile support: a dedicated viewer-and-revert web view, not a responsive port

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-16 |
| **Deciders** | Ry |

## Context

Mobile appeared in no transcript and no planning document — it entered the project through a
Notion task ([Add mobile functionality to build plan](https://app.notion.com/p/39fc70e5c7b481c483c3eb08ed0e7c1e))
and was ruled by Ry on 2026-07-16; the rulings are recorded in
[pre-planning summary 03](../pre-planning/summaries/03-mobile-build-1-scope.md).

The pressure that forced a decision: pdpd's desktop surface is a multi-panel NL editing
environment (chat · preview · before/after · bulk grid) whose value lies in external sources
and natural-language power. Phones cannot carry that surface honestly — and a diminished
phone edition would still be *claimed* as "pdpd on mobile." Meanwhile there are genuinely
mobile-shaped jobs: checking catalog revenue on the road, fixing a teammate's setting
remotely, and above all **reverting a bad batch the moment it's spotted** — an emergency
action whose value is highest precisely when the user is away from a desk.

## Decision

Build 1 ships a **dedicated mobile web view — installable PWA-lite (manifest, home-screen
icon, standalone window), online-only, in the browser, no native app** — that is strictly a
**metrics viewer, a current/past-PDP viewer, and a version-control viewer-and-revert tool**:
returning login only (no mobile onboarding), catalog reporting over the tier's tracked-SKU
population (summary 01 R8: ≥1 sale in the trailing **30 days** free / **2 years** paid, plus
every pdpd-published SKU on any tier), admin-only team-settings editing, a file-browser PDP viewer
(live version → new tab; past versions → in-app, view-only), background jobs + activity log
(a requirement, for debugging and security), and **revert of one PDP or an entire batch run**
— the sole mobile action that touches a live store. A phone gets no NL prompt, no batch
creation, no publish path except revert, and **no access to the desktop UI**. **Tablet support
is pushed to a future release entirely.** Inside the desktop editor, merchant-PDP preview at
phone width is in scope, and mobile-layout QA is **preview-only human judgment** — no
automated visual check in v1.

## Alternatives considered

| Option | Why not |
|---|---|
| Responsive collapse of the desktop app | Produces exactly the "weak version claiming features" Ry ruled against; three side-by-side panels have no honest phone form. |
| Feature-parity mobile editing (Bolt/Lovable-style phone chat) | Same objection, stated positively: the desktop's strength is the claim; a diluted NL editor undercuts it. Hard-restricted out of v1. |
| Native app (iOS/Android) | App-store cost and release friction for a v1 surface that is read-mostly; the browser reaches every phone today. |
| Full PWA (offline, push) | Online-only viewer needs no offline story yet; push (batch-finished → revert) is a natural later pairing, not a v1 requirement. |
| Tablet as a third target (full app or limited view) | Ry: pushed to a future release. A third layout target multiplies design/QA surface before the first is proven. |
| Automated mobile visual QA at publish time | Rendering costs seconds + infrastructure per page and bulk runs multiply it — the same economics that kept the preservation judge text/link-based (summary 01 R7 Q17, [preservation-judge research](../research/preservation-judge-technique.md)). |

## Consequences

**What this buys us.** An honest mobile story ("view everything, revert anything, edit
nothing") that cannot embarrass the desktop product; the highest-value emergency action —
batch revert — available from a pocket; one mobile layout target instead of three; no app
store; the desktop editor keeps a single-audience design.

**What it costs us.** A second, separate front-end surface to design, build, and test —
small, but real; a mobile user who wants to fix a typo must still find a desktop; tablets are
nobody's target in v1 and must be told so rather than left to degrade.

**What it makes harder to change later.** The mobile view's identity as *viewer + revert* will
be load-bearing in marketing, docs, and user habit — later adding phone editing is easy
technically but reverses a stated product position. The PWA-lite (online-only) choice bakes in
no offline data layer; adding offline later means retrofitting caching/sync onto APIs designed
for live reads. And auth must support "returning login only" on mobile from day one — session
issuance that assumes a desktop-completed onboarding.

## Revisit when

- A future release takes up **tablet support** (the explicit deferral here), or
- paying merchants demonstrably ask to *edit* — not just revert — from a phone, or
- the jobs/activity surface grows push-notification demands that pull the full-PWA option
  forward, or
- a future transcript or ruling touches mobile (re-open
  [summary 03](../pre-planning/summaries/03-mobile-build-1-scope.md) with a dated round and
  supersede this ADR if the strategy itself changes).
