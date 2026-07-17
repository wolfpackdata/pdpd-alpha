# Design Principles

> **Status:** **written** — v1.0.0 design batch, 2026-07-16.
> **Built from:** [summary 05](../pre-planning/summaries/05-design-direction-rulings.md)
> (tone, anti-references, preview guarantee) ·
> [summary 01](../pre-planning/summaries/01-vision-and-core-concept.md) (UX cues, safety
> posture) · the [references](references/) (brand teardown, sketches).

## Purpose

The handful of rules that settle design arguments without another meeting. Each principle
is derived from Ry's rulings, is falsifiable, and **forbids something** — a principle that
forbids nothing is decoration.

## The principles

### 1. The preview is the truth — exactly as live

The preview pane renders the PDP **exactly as it will look on the merchant's site**, in the
site's own CSS. **Forbids:** any in-preview highlighting, strikethrough, badges, or diff
annotation; any generic/approximate preview; any overlay that makes the preview not-the-page.
A diff is a *conversation* artifact — GitHub-style text, in the chat pane, on request.
*(Ry: "The point of the preview pane is it's exactly how it will look on their site." —
summary 05 §2–3.)*

### 2. Safety is shown, never performed

Trust is expressed by **what the user can verify**, not by reassurance theater: the
before/after carousel against the *live published* page, the Preservation Report naming the
business consequence, the Version Manager's always-there baseline, the visible spend meter,
the primary image *reading* as locked. **Forbids:** progress theater around safety checks;
a "verified ✓" that links to nothing; hiding the judge's findings behind a toggle; any
surface that implies the confidence sample — not the 100% judge — is the safety net.

### 3. Never complicated, never "a new AI chat to figure out"

pdpd must not *feel* like: ChannelAdvisor/Rithum, Salesforce, SAP, Windows, or macOS — and
must not look like Shopify's admin (summary 05 §9). **Forbids:** a blank chat canvas as the
home surface (the editor opens on the *page*, with the chat as a drawer); settings sprawl;
dashboard-first IA; any flow whose first screen requires reading documentation. The user is
assumed proficient with browser apps — walkthroughs are *very basic steps*, not tutorials.

### 4. Merchant-native vocabulary, zero dev/git/AI jargon

UI copy speaks e-commerce operator: SKU, PDP, variant, metafield, conversion, revenue.
**Forbids** in UI copy: "deploy" (say **publish**), "commit" (say **version**), "judge"
(say **safety check**), "agent" (nobody sees the word), "diff" (unless the user asked for
one — they opted into the word), "draft" for the thing being edited (it is the **WIP PDP**;
"draft PDP" = a saved unpublished version; "saved bulk action" = a saved bulk setup).

### 5. Personality at the edges — Petey's register

The voice is a **sharp coworker**: direct, confident, plainspoken, real energy — a person,
never a system. The chat persona is **Petey** (Petey the PDP maker; avatar placeholder in
build 1 — summary 06 F3). Wit lives in wins, onboarding, idle moments; **dead straight
during edits, reviews, publishes, and every error.** **Forbids:** emoji in workflow copy;
apology padding; jokes anywhere near a live-page action; system-voice passive constructions
("an error has occurred").

### 6. Bad news is safety-first, two registers

When a live page or revenue is involved, lead with what is safe (*"Your live site is
untouched"*), then what broke, then the next step. Everywhere else: plain and fix-forward.
**Forbids:** burying the safety status below the error; error copy that names the failure
without naming the state of the store.

### 7. Show the mismatch; reality wins by default; keep the undo

When pdpd's record disagrees with the store (merchant-deleted media, a live page that
changed), the UI surfaces both **once, at the moment it's relevant**, defaults to reality,
and keeps the undo — greyed-out media with ↩/✕ is the archetype. **Forbids:** blocking
modals demanding reconciliation; silent background resolution; nagging.

### 8. The meter is on the table

Today's spend is on-screen; every bulk run states its cost before it runs; a cap breach is
forecast, never discovered. **Forbids:** cost surfaces that require visiting billing;
any spend the user learns about from an invoice; disabled buttons where the three-doors
choice belongs.

### 9. Asymmetric friction

Friction is proportional to blast radius. Loading a page, iterating, undoing: zero-friction
(paste a URL → it loads). Publishing: one deliberate approval. Reverting: are-you-sure.
Overriding a hard safety failure: per-product, typed, logged — deliberately hostile, never
bulk. **Forbids:** confirmation dialogs on safe acts (saving a draft PDP does not ask "are
you sure"); one-click paths to dangerous ones.

## The anti-references, as a checklist

From summary 05 §9 — a screen fails review if a reasonable person would say it feels like:
ChannelAdvisor/Rithum · Salesforce · SAP · Windows · macOS · Shopify's admin · "a new AI
chat product." The positive direction is the committed
[sketches](references/sketches/) on the
[wolfstrategyllc.com brand tokens](references/apps/ai-coaching-intake.md) — navy-dark,
coral rationed, preview-dominant.

## Open questions

- [ ] _(none — each principle traces to a ruling; the enforcement surface is design review)_
