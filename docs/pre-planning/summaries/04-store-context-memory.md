# 04 — AI Store-Specific Context Memory

| | |
|---|---|
| **Source** | Ry's rulings, 2026-07-16 — delivered on the [Add "AI Store-specific context memory" function](https://app.notion.com/p/39fc70e5c7b480d0b56cfdf3773af531) Notion task (task body, a two-layer addendum, and a four-question clarifying batch). **Not a Loom transcript** — same precedent as [`03-mobile-build-1-scope.md`](03-mobile-build-1-scope.md). |
| **Recorded** | 2026-07-16 (rulings, in writing) |
| **Summarized** | 2026-07-16 |
| **Status** | draft → under review → **settled** (2026-07-16) |

> ✅ **Settled at birth.** Every statement in this document is a direct Ry ruling — the task
> body's stream-of-consciousness layer was resolved by the same-day addendum and clarifying
> batch, so there is no draft/review gap to close. [`planning/`](../../planning/),
> [`spec/`](../../spec/), and [`design/`](../../design/) may build on it. Re-open by adding a
> dated round if a future transcript or ruling touches context memory.
>
> **Why this document exists:** context memory appears in **no transcript** — the subject
> entered the project through the Notion task above (drafted and ruled 2026-07-16). The docs
> rule that every downstream doc traces upward to a sanctioned source means those rulings
> need a pre-planning home; this is it.

## Conviction key

All points below are **[DECIDED]** unless tagged otherwise — they are rulings, not musings.
The one softer tag used: **[PROPOSED]** — a detail Claude proposed that Ry has seen without
objection, but has not explicitly ruled; the spec/design docs should treat these as defaults,
not fixtures.

---

## 1. The ruling in one paragraph

pdpd gets a **store-specific context memory**: free-text context, CLAUDE.md-style, that is
read in with pdpd's AI work so a merchant's standing instructions apply store-wide without
being restated per prompt. It comes in **two layers** — an **admin-settings store-level
context** and a **store-user-level context** — with the admin layer authoritative.
**[DECIDED]**

## 2. The two layers

| | Admin store-level context | Store-user-level context |
|---|---|---|
| **Lives in** | Admin settings | The user's PDPD editing session |
| **Editable by** | Admin-level accounts only | Any user (their own only) |
| **Scope** | The whole store, every user | Per user, per store |
| **Injected into** | **Every AI surface** — generation, fixing, beautifying, experiments, A/B copy, categorization — chat or not | **That user's chat/editing sessions only**; non-chat AI operations run without it |
| **Persistence** | Store setting — persists until an admin changes it | **Persists per user + store** — there every time that user opens a PDPD editing session on that store |

All five rows **[DECIDED]** — the injection-scope and persistence cells from the 2026-07-16
clarifying batch ("Admin everywhere, user in chat"; "Persists per user+store").

## 3. Precedence — admin wins

When the admin store context and a user's own context conflict, **the admin context is
authoritative**: the user context layers on top but can never override or contradict it —
guardrails hold. **[DECIDED]**

## 4. Field shape — free text, tight cap

Each layer is a **single free-text field with a tight character cap**, to keep prompt
overhead down — no imposed structure. **[DECIDED]** The exact cap (~2,000 characters was the
figure floated in the clarifying batch) is **[PROPOSED]** — spec should treat ~2k as the
default until Ry pins a number.

## 5. Permissions — AI settings are admin-only

The admin store-level context — **and all AI settings in pdpd's admin settings** — are
editable only by admin-level accounts. The store-user-level context is the deliberate
exception: any user edits their own, inside their own session. **[DECIDED]**

## 6. What context memory IS NOT in v1

- **No account-wide context.** v1 is store-level only; account-wide context is a **v2
  candidate if we think it's useful after testing v1**. **[DECIDED]**

## 7. The worked example (Ry's guardrail, verbatim)

The kind of standing instruction the field is for:

> "every PDP has the table of part number data and specifications as the first thing in the
> description, then bullet points if they exist, and then any in-line media if it exists, and
> then paragraph-style text. do not deviate from this general format" *(Ry, task body,
> 2026-07-16)*

This doubles as a spec-grade example of an admin-layer guardrail the agent cannot violate.

## 8. Scope calls

| In v1 | Deliberately out (v1) | Later / maybe |
|---|---|---|
| Admin store-level context, injected into every AI surface | Account-wide context | Account-wide context (v2, if v1 testing shows value) |
| Store-user-level context, per user + store, chat/editing sessions only | Any structure beyond a single free-text field per layer | |
| Admin-wins precedence | | |
| Tight per-field character cap | | |

## 9. Open questions & contradictions

- [ ] Exact character cap per field (~2k **[PROPOSED]** — needs Ry's number before spec settles)

## 10. Notable verbatim

> "User can write context into a field in store-specific settings that is read in with all
> PDPD chats, similar to a CLAUDE.md that will apply store-wide." *(Ry, task body, 2026-07-16)*

> "there will be a admin-settings-store-level context which is updated in admin settings.
> there will be another store-level context at store-user-level which is editable by any user
> inside their PDPD editing session" *(Ry, 2026-07-16, chat — the two-layer addendum)*
