# 0011 — The Shopify app installs; the pdpd backend calls

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-31 |
| **Deciders** | Ry |
| **Source** | Ry's rulings of 2026-07-31, recorded on [#120](https://github.com/wolfpackdata/pdpd-alpha/issues/120) / [#121](https://github.com/wolfpackdata/pdpd-alpha/issues/121) and in [`integrations/shopify-app.md`](../integrations/shopify-app.md) · [spec 04 §1](../spec/04-platform-adapters.md) · [ADR 0001](0001-v1-platform-support.md) · [ADR 0009](0009-v1-application-stack.md) |

## Context

pdpd's Shopify support was specified before there was a Shopify app. [Spec 04](../spec/04-platform-adapters.md)
gave the adapter a `connect_read(oauth)` capability and [design 04](../design/04-key-flows.md)
gave the onboarding wizard an *"Authorize (read)"* step, both written as though pdpd itself runs
the OAuth flow and the merchant never leaves pdpd.ai. The [flow A](../design/04-key-flows.md)
step that mentions the app at all only says Shopify *"may require installing"* it.

Meanwhile a real registered app exists — [`wolfpackdata/pdpd-shopify-app`](https://github.com/wolfpackdata/pdpd-shopify-app),
Node on React Router 7 with Prisma — because Shopify makes several things available *only* to a
registered app: the install and OAuth surface a merchant clicks through, a presence in Shopify
admin, app-specific webhooks declared in `shopify.app.toml`, and the App Store distribution rails
[ADR 0001](0001-v1-platform-support.md) names as a reason Shopify was chosen at all.

That creates a question the spec never answered: **two codebases can both talk to Shopify — which
one does?** The Node app has Shopify's own libraries and the merchant's session. The Python
backend has a complete adapter (`backend/src/pdpd/adapters/shopify/`) that already speaks the
GraphQL Admin API directly. Left unruled, the answer would have been decided incrementally, one
convenient mutation at a time.

The pressure making it urgent: [spec 04 §1](../spec/04-platform-adapters.md) is binding —
*nothing outside an adapter touches a platform API* — and the write-back safety sequence
(pre-read → conflict detection → field-scoped write → read-back → version commit, spec 04 §5) is
the thing that keeps pdpd from breaking a live store.

## Decision

**The app installs; the backend calls — and the merchant's install of the app *is* the
authorization step.**

1. **`pdpd-shopify-app` owns install, OAuth consent, and webhook receipt**, and passes the
   resulting offline access token to the pdpd backend. It is not a standalone product; scope
   decisions in it are made in service of pdpd.
2. **The pdpd backend makes every Shopify Admin API read and write**, through its Python adapter
   — including billing mutations and usage records, which are Admin GraphQL like anything else.
   The app never writes to a store.
3. **Onboarding hands off and resumes.** The wizard sends the merchant to install the app on
   their store, with instructions covering what Shopify (not pdpd) is about to ask them, and the
   merchant **continues the wizard where they left off** once the install completes. The install
   is not a prerequisite the merchant arranges beforehand; it is a step *inside* onboarding.
4. **The embedded admin UI stays thin in v1.0.0** — connection status, granted scopes, last sync,
   and a deep link into pdpd.ai. No PDP editing inside Shopify admin.

## Alternatives considered

| Option | Why not |
|---|---|
| **The Node app calls the Admin API; the backend stays out of Shopify** | The write-back safety sequence would have to exist in two languages, and the second implementation is the one that eventually skips a step. It would also strand the working Python adapter and contradict spec 04 §1. |
| **Split by operation** — app does writes (it holds the session), backend does reads | The worst of both: two implementations *and* an unclear rule about which side owns a given call. Every new operation becomes an argument. |
| **No registered app; pdpd runs OAuth itself as a custom/private app** | Forfeits app-specific webhooks, any presence in Shopify admin, and the App Store rails — which [ADR 0001](0001-v1-platform-support.md) counts as a reason to be on Shopify. Custom apps also cannot be distributed to other merchants, which ends the business. |
| **Merchant installs the app out-of-band, then starts onboarding** | Makes the merchant sequence two unrelated-looking actions and land in a wizard that assumes work they may not have done. The blocking wizard exists precisely so nothing is left to assumption. |
| **A full editing surface embedded in Shopify admin** | A second editing surface is a second product to design, build, review, and keep truthful. The real workspace is the pdpd SPA. |

## Consequences

**What this buys us.** One implementation of the write-back safety sequence, in the language the
adapter is already written in. The `PlatformAdapter` interface stays honest — BigCommerce and
WooCommerce have no app to install, and the adapter boundary is what absorbs that difference
rather than leaking it upward. And the merchant gets Shopify's own consent screen, which is the
one they already trust.

**What it costs us.** A distributed system where there was one deployable. Every install now moves
a **credential across a network boundary between two processes in two languages**, which is a
security boundary that has to be designed, authenticated both ways, rotated, and revoked
([#124](https://github.com/wolfpackdata/pdpd-alpha/issues/124)). Onboarding gains a round trip
through a domain pdpd does not control, with all the failure modes that implies — denied installs,
abandoned tabs, merchants who never come back
([#126](https://github.com/wolfpackdata/pdpd-alpha/issues/126)). Two repos must agree on the
pinned API version and the write-scope list forever.

It also **breaks the store-email identity check**. That check — *the connection must be
authenticated by an email associated with the official store account*
([planning 01 §4 FR-1](../planning/01-product-requirements.md)) — assumed pdpd ran the login and
saw who logged in. Shopify's offline token is shop-scoped and carries **no user identity**, so
under this decision the check has no source. Resolving that is
[#123](https://github.com/wolfpackdata/pdpd-alpha/issues/123), and it is not resolved here.

**What it makes harder to change later.** Moving Admin API calls into the app. Once the backend
owns the write path, the safety sequence, the version store, and the meter are wired to it; a
later "just do this one mutation in the app" is not a small change but the beginning of the second
implementation this ADR exists to prevent. The rule is meant to be load-bearing, and the cost of
reversing it should be paid deliberately.

## Revisit when

- **Shopify makes an Admin API capability reachable only from an embedded app context** — a
  session-token-only surface with no offline-token equivalent. That is a real constraint rather
  than a convenience, and would justify a narrow, named exception rather than a general one.
- **A second platform gains a comparable install-based app model** and the two hand-offs are
  different enough that "the app installs, the backend calls" stops describing both. At that
  point the pattern belongs in the adapter interface, not in a Shopify-specific ADR.
- **The App Store listing is abandoned.** Much of the reason for a registered app is
  distribution; without it, the calculus that makes a separate Node deployable worth its cost
  changes.
