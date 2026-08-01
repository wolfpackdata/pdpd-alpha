# 0013 — The paid tier is proven first; the Shopify write grant is part of the install

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-31 |
| **Deciders** | Ry |
| **Source** | Ry's direction of 2026-07-31 · [`integrations/shopify-app.md` §6](../integrations/shopify-app.md) · [ADR 0011](0011-the-shopify-app-installs-the-backend-calls.md) · [spec 04 §1](../spec/04-platform-adapters.md) · [planning 05](../planning/05-pricing-and-packaging.md) |

## Context

pdpd was specified around a **two-stage connection**: read scopes at connect (the plagiarism
gate), and write scopes at a **second, explicit authorization** requested at first publish. It is
written into [spec 04 §1](../spec/04-platform-adapters.md) (`connect_write`),
[spec 03](../spec/03-data-model.md) (`store_connection`, two rows), [spec 02
§7](../spec/02-technical-architecture.md), [spec 08 §1](../spec/08-security-and-compliance.md),
[planning 01 §6](../planning/01-product-requirements.md), and the onboarding and publish flows in
[design 04](../design/04-key-flows.md).

The staging exists to serve the **forever-free read-only tier**
([planning 05 §3](../planning/05-pricing-and-packaging.md)) and the funnel built on it: a
front-line user proves pdpd's value with **zero write access**, and asks their boss for a write
scope only once the tool has earned it ([planning 06 §3](../planning/06-go-to-market.md)). Under
that model, an installed pdpd that could not write was a *feature*.

[ADR 0011](0011-the-shopify-app-installs-the-backend-calls.md) then made the merchant's **install
of the Shopify app** the authorization step. That put the staging under load from a direction it
was never designed for: on Shopify a scope change is not a quiet second OAuth call — declaring
`write_products` makes Shopify **re-prompt every already-installed merchant** and fire
`app/scopes_update`.

Ry's direction resolves it by settling **what gets built and exercised first**.

## Decision

**pdpd builds and tests the paid tier first, and the Shopify app carries write permission from
the beginning.**

1. **The paid tier is the first build-and-test target.** Every feature — including publishing to
   a live store — must be exercisable end to end, and an install that cannot write cannot
   exercise most of them. This is a **sequencing decision about the build**, not a reduction of
   the product: it says which path is proven first, not which paths exist.
2. **On Shopify, `write_products` is declared in `shopify.app.toml` and granted in the install
   consent**, alongside the read scopes. **There is no staged second write authorization on the
   Shopify path.** This supersedes the two-stage connection model *for Shopify*.
3. **The free tier is unchanged as a product commitment** — forever-free, read-only, on the terms
   in [planning 05 §3](../planning/05-pricing-and-packaging.md). Nothing here removes it, delays
   its shipping, or reduces its scope. What changes is **what enforces its read-only-ness on
   Shopify**: previously the platform did, because pdpd held no write scope; now **pdpd's own
   entitlement does**, because the grant arrives with the install. A free-tier Shopify merchant
   is one pdpd *will not* write for, rather than one it *cannot* write for.
4. **Whether to restore platform-enforced read-only is open.** Ry named a **second, separately
   listed read-only Shopify app** as a live possibility on convenience grounds. It is not
   decided, and neither answer is designed around here — but staged write consent is **not** to
   be re-introduced as a way of pre-solving it.
5. **A broader grant is not a broader promise.** Holding `write_products` from install changes
   **nothing** in pdpd's hard constraints
   ([planning 01 §3](../planning/01-product-requirements.md)): no product or page is ever
   created, only explicitly mapped fields are written, media stays additive, and no theme-write
   scope is ever requested. The gate on publishing becomes **pdpd's own** — entitlement plus the
   user's explicit approval of each change — rather than the absence of a scope.

**BigCommerce is not ruled here. [ASSUMPTION]:** the same paid-first logic points at requesting
write scopes at connect on every platform, but Ry's direction named Shopify, so
[spec 04 §3](../spec/04-platform-adapters.md) keeps the staged shape until he says otherwise.

## Alternatives considered

| Option | Why not |
|---|---|
| **Keep the second write consent, ship paid on top of it** | The consent is a scope change on an installed app, so Shopify re-prompts every merchant anyway — the staging buys a *worse* version of the same interruption, at first publish, which is the highest-intent and least forgiving moment in the product. |
| **Prove the free path first, add write later** | Inverts the build order Ry set, and proves the least of the product: most features — publish, bulk, versions in anger, the meter — cannot be exercised at all without write. |
| **Declare `write_products` but withhold it behind a runtime flag until first publish** | Consent has already been given; the flag is pdpd pretending otherwise. It keeps the two-stage complexity while losing the one thing it bought (an honestly read-only install). |
| **Decide the second-read-only-app question now, in this ADR** | It depends on facts nobody has yet: App Store rules for two apps from one developer, and whether entitlement-enforced read-only is legible enough to a merchant to be worth one listing instead of two. Deciding it now would be guessing under a deadline that does not exist. |

## Consequences

**What this buys us.** One consent, at the moment a merchant is most willing to grant it — during
onboarding, when they are already installing something. Publishing works the first time it is
tried, which is what makes every paid feature testable end to end.

**What it costs us — the free tier's read-only-ness stops being provable by the platform.**
"Prove it with zero write access, then ask your boss"
([planning 06 §3](../planning/06-go-to-market.md)) still works as a *motion* — a free-tier
merchant on Shopify still cannot publish from pdpd — but the guarantee behind it changes
register, from *"pdpd holds no permission to write"* to *"pdpd holds the permission and does not
use it."* That is a **weaker claim to a nervous merchant**, and it is the claim onboarding copy
now has to make well. **The install consent also becomes the first hard ask** rather than the
last, and copy that leaned on *"read-only until your first publish"* is no longer true on Shopify
and must not be shown there.

**What it changes downstream.** [Spec 03](../spec/03-data-model.md)'s `store_connection` no longer
has two rows on the Shopify path; [design 04](../design/04-key-flows.md)'s flow A must say what
the merchant is actually granting; and free-tier enforcement on Shopify becomes an **entitlement
check pdpd must not get wrong** — the write path has to refuse a free-tier store even though the
token in hand would succeed. That check deserves a test of its own.

**What it does not change.** The store-email identity check
([#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123)) is still unresolved and still
blocking — a broader grant makes an unverified connection **more** consequential, not less.

**What it makes harder to change later.** Re-introducing a read-only install. Once merchants have
consented to `write_products`, a later read-only mode is a product promise pdpd enforces in its
own code rather than something Shopify enforces for it — which is exactly the asymmetry that
makes hard constraint #1 (*never create a page or product*) the load-bearing promise it is.

## Revisit when

- **Ry decides whether a second, read-only Shopify listing is worth it** — that would put
  platform-enforced read-only back under the free tier, and re-opens item 4.
- **App Store review objects to the scope breadth at install** — a reviewer asking why an app
  requests write before demonstrating value is a real possibility, and the answer is either the
  narrower promise or a return to staging.
- **A platform makes an update-only write scope available.** `write_products` grants create and
  delete along with update; a narrower scope would let the platform enforce the promise pdpd
  currently enforces in code.
