# Test sites

The three e-commerce storefronts Ry runs so pdpd has real stores to be built and tested
against — one per supported platform — instead of borrowing a client's live business.

| Document | Covers |
|---|---|
| [`00-overview.md`](00-overview.md) | **Source of truth.** Why we run our own storefronts, the three sites, what each one exists to exercise, and the rules of engagement that apply because all three are real transacting businesses. |
| `01-pack-that-bowl.md` | _(not written)_ Comprehensive build plan — Shopify. |
| `02-wolfpack-ai-coaching.md` | _(not written)_ Comprehensive build plan — BigCommerce. |
| `03-music-life-store.md` | _(not written)_ Comprehensive build plan — WooCommerce. |

## How these documents relate

[`00-overview.md`](00-overview.md) is the **alignment document**. The per-site build plans are
comprehensive on their own site and **cite the overview as their source of truth** — where a
build plan and the overview disagree, the overview wins, or the overview gets amended first.

Nothing in this folder is a decision. Where a test-site choice constrains pdpd itself, it gets
an ADR in [`../decisions/`](../decisions/).
