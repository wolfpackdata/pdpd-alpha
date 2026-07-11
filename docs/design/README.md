# Design

**How pdpd looks and feels.** The specification says what the software does; this says what
the merchant experiences while it does it.

| Document | Covers |
|---|---|
| [`01-design-principles.md`](01-design-principles.md) | The rules that settle design arguments |
| [`02-information-architecture.md`](02-information-architecture.md) | How the product is organized |
| [`03-design-system.md`](03-design-system.md) | pdpd's own visual language |
| [`04-key-flows.md`](04-key-flows.md) | The screens, in order, for the journeys that matter |
| [`05-component-inventory.md`](05-component-inventory.md) | Every component the flows need |
| [`references/`](references/) | Example apps and screenshots Ry supplies as direction |

## One distinction worth keeping straight

pdpd has **two** design systems in play, and they must never be confused:

1. **pdpd's own** — the visual language of the application itself. That is what this folder
   specifies.
2. **The merchant's** — extracted from their site during ingestion and consumed by the agent
   as *data*, so generated pages come out on-brand. That is a
   [data model](../spec/03-data-model.md) and [agent](../spec/05-ai-agent-and-guardrails.md)
   concern, not a design-folder one.
