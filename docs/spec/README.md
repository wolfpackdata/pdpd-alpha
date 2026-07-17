# Specification

**How pdpd works.** The planning documents say what to build; these say how it behaves and
how it is built. A developer — human or agent — should be able to implement from these
without guessing.

| Document | Covers |
|---|---|
| [`01-functional-specification.md`](01-functional-specification.md) | Behavior, capability by capability |
| [`02-technical-architecture.md`](02-technical-architecture.md) | Services, boundaries, stack, request flow |
| [`03-data-model.md`](03-data-model.md) | The normalized, platform-independent PDP schema |
| [`04-platform-adapters.md`](04-platform-adapters.md) | The adapter interface; Shopify + BigCommerce now, WooCommerce shape specced ([ADR 0007](../decisions/0007-v1-platform-staging.md)) |
| [`05-ai-agent-and-guardrails.md`](05-ai-agent-and-guardrails.md) | What the agent may do — and what it may never do |
| [`06-api-surface.md`](06-api-surface.md) | The internal frontend↔backend contract (public API is later) |
| [`07-test-instance.md`](07-test-instance.md) | Isolated-profile test instance — **required** |
| [`08-security-and-compliance.md`](08-security-and-compliance.md) | We hold write credentials to live stores |
| [`09-testing-strategy.md`](09-testing-strategy.md) | How we prove it works |
| [`10-observability-and-ops.md`](10-observability-and-ops.md) | Running it in anger |

## Three things the spec must not lose

1. **The platform is a plugin.** The data model is normalized and platform-independent, and
   every platform sits behind an adapter. This is what keeps the Adobe Commerce deferral —
   and any future platform — a cheap decision to reverse. See
   [`../decisions/0001-v1-platform-support.md`](../decisions/0001-v1-platform-support.md).

2. **Nothing reaches a live store without review.** Review-before-apply is a hard gate, not a
   preference toggle. pdpd edits real merchants' real revenue pages at a scale where a
   confident mistake is a catastrophe rather than an inconvenience.

3. **The test instance is not optional.** [`07-test-instance.md`](07-test-instance.md) exists
   because Ry will both use and test this app, and a factory-fresh instance must be able to
   run beside his production one without touching its data. The single-overridable-data-
   directory seam that makes it possible is an architectural decision — it has to be made
   before the first line of storage code, not bolted on after.
