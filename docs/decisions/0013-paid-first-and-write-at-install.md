# 0013 — The paid product ships first; the Shopify write grant is part of the install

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
scope only once the tool has earned it ([planning 06 §1](../planning/06-go-to-market.md)). Under
that model, an installed pdpd that could not write was a *feature*.

[ADR 0011](0011-the-shopify-app-installs-the-backend-calls.md) then made the merchant's **install
of the Shopify app** the authorization step. That put the staging under load from a direction it
was never designed for: on Shopify a scope change is not a quiet second OAuth call — declaring
`write_products` makes Shopify **re-prompt every already-installed merchant** and fire
`app/scopes_update`.

Ry's direction resolves it by changing what v1.0.0 is aiming at.

## Decision

**pdpd builds the paid product first, and the Shopify app carries write permission from the
beginning.**

1. **v1.0.0 targets the paid product.** Every feature — including publishing to a live store —
   must be usable the moment a merchant finishes onboarding. An install that cannot write is an
   install whose paid features are dead on arrival.
2. **On Shopify, `write_products` is declared in `shopify.app.toml` and granted in the install
   consent**, alongside the read scopes. **There is no staged second write authorization on the
   Shopify path.** This supersedes the two-stage connection model *for Shopify*.
3. **The free / trial tier is deferred, not cancelled.** How a read-only experience reaches
   Shopify merchants — entitlement-gating inside this same app, or a **second, separately listed
   read-only Shopify app** — is **undecided**, and Ry named the separate app as a live
   possibility on convenience grounds. **Nothing in v1.0.0 is designed around either answer**,
   and staged write consent is not to be re-introduced as a way of pre-solving it.
4. **A broader grant is not a broader promise.** Holding `write_products` from install changes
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
| **Ship the free tier first, add write later** | Inverts the direction. It also front-loads the clipboard hand-off — the least defensible surface pdpd has — as the thing v1.0.0 is judged on. |
| **Declare `write_products` but withhold it behind a runtime flag until first publish** | Consent has already been given; the flag is pdpd pretending otherwise. It keeps the two-stage complexity while losing the one thing it bought (an honestly read-only install). |
| **Decide the free-tier shape now, in this ADR** | It depends on facts nobody has yet: App Store rules for two apps from one developer, whether entitlement-gating is legible to a merchant, and what the trial is even for once the paid product exists. Deciding it now would be guessing under a deadline that does not exist. |

## Consequences

**What this buys us.** One consent, at the moment a merchant is most willing to grant it — during
onboarding, when they are already installing something. Publishing works the first time it is
tried, which is what makes the paid product demonstrable. And the v1.0.0 acceptance run stops
straddling two products.

**What it costs us — and this is the real price: the funnel's core mechanic goes on hold.**
"Prove it with zero write access, then ask your boss" ([planning 06 §1](../planning/06-go-to-market.md))
was the go-to-market wedge, and it is not available to a merchant who must grant `write_products`
to install at all. **The install consent is now the first hard ask** rather than the last, and
copy that leaned on *"read-only until your first publish"* is no longer true on Shopify and must
not be shown there.

**What it changes downstream.** [Spec 03](../spec/03-data-model.md)'s `store_connection` no longer
has two rows on the Shopify path; [design 04](../design/04-key-flows.md)'s flow A must say what
the merchant is actually granting; [planning 01 §7](../planning/01-product-requirements.md)'s
acceptance criteria ran the loop *"on free and paid paths both"* and the free half now depends on
a deferred decision.

**What it does not change.** The store-email identity check
([#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123)) is still unresolved and still
blocking — a broader grant makes an unverified connection **more** consequential, not less.

**What it makes harder to change later.** Re-introducing a read-only install. Once merchants have
consented to `write_products`, a later read-only mode is a product promise pdpd enforces in its
own code rather than something Shopify enforces for it — which is exactly the asymmetry that
makes hard constraint #1 (*never create a page or product*) the load-bearing promise it is.

## Revisit when

- **Ry decides the free / trial tier's shape** — same app or a second listed app. That decision
  re-opens item 3 and may re-open the funnel argument above.
- **App Store review objects to the scope breadth at install** — a reviewer asking why an app
  requests write before demonstrating value is a real possibility, and the answer is either the
  narrower promise or a return to staging.
- **A platform makes an update-only write scope available.** `write_products` grants create and
  delete along with update; a narrower scope would let the platform enforce the promise pdpd
  currently enforces in code.
