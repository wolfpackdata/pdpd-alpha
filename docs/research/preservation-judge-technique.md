# The preservation judge — how to prove we didn't break the page

| | |
|---|---|
| **Question** | [Q17](../pre-planning/summaries/01-vision-and-core-concept.md#publishing--safety) — *"What does the preservation judge actually protect, and how?"* Assigned to Claude in editing round 1: *"you research this question on your own, and think like a customer who is afraid of breaking 3rd party code on their PDP."* |
| **Answers** | The technique. The per-platform hazards live in [`pdp-preservation-risk-by-platform.md`](pdp-preservation-risk-by-platform.md). |
| **Status** | Research — recommendation, not yet an ADR |
| **Written** | 2026-07-13 |

> *"It's crucial that PDPD not interfere with that code or it is just brutal for the client and we
> will get terrible reviews and we will break sites."* — Ry, `[11:18]`

## The finding that changes the architecture

**The preservation judge cannot be a diff, and it must not be an LLM.**

Both halves of that are load-bearing, and both are counterintuitive enough to be worth stating
before anything else.

**Why not a diff.** Every diff — text, HTML word-diff, DOM-tree diff, visual — is a function of
*the whole document*. But in pdpd the whole document is **supposed to change**. That's the
product. Run a diff on an intentional rewrite and you get a document where every line is flagged;
the one line that matters (*the review widget's `<div>` is gone*) is one flag among four thousand.
Diffs answer *"what changed?"* — which is the wrong question. The right question is **"is anything
that mattered gone?"**, and that is answered by an **inventory**, not a comparison.

So: before the rewrite, extract from the original an explicit **manifest of load-bearing
entities** — scripts, pixels, widget mount points, shortcodes, structured data, anchor targets.
After the rewrite, extract the manifest again and assert `manifest(original) ⊆ manifest(new)`.
Prose churn is invisible to this check *because prose is not in the manifest*. That property is
what makes it usable at all.

**Why not an LLM.** The judge's failure mode has to be considered, not just its accuracy. An LLM
judge fails by confidently reporting *"all pixels and widgets intact"* over an output where they
aren't — a false negative that **ships a broken store**, which is precisely the outcome the
component exists to prevent. A deterministic extractor fails the other way: it protects something
that didn't need protecting, and costs a merchant one click. Given the asymmetry, there is only
one defensible choice.

And there is a deeper point, which I'd defend hard: **pdpd's pitch is a *provable* guarantee.**
The moment a model can say "looks fine to me" and a description goes live, that guarantee becomes
probabilistic, unauditable, and un-regression-testable — you cannot explain to a merchant whose
store broke why you published, and you cannot promise it won't recur. A deterministic check either
found `<script src="…facebook…">` in the output or it didn't. **No prompt can talk it into
hallucinating that a pixel survived.**

The LLM's correct role here is to **author the rules, not enforce them** — see §5.

## 1. The move that mostly dissolves the problem: fence-and-mask

Before anything is judged, it should be made **impossible to break** in the first place.

Extract every load-bearing entity from the original and **replace it in place with an opaque
token** (`⟦PDPD:7⟧`). Send the model only the prose and the tokens, with an instruction to preserve
tokens verbatim. Re-inject afterward.

**The model cannot delete what it never saw.**

For the majority of pages this collapses the judge's job to a trivial assertion — *every token came
back exactly once, and re-injection yields a valid tree* — and it cuts the rewrite's own token cost,
because you stop paying to send a minified vendor script to a model that has no business reading it.

The full manifest check still runs behind it (masking can't cover attributes on prose elements, or
entities introduced between mask and publish, and defense in depth is the entire point). But
**fence-and-mask is the highest-leverage decision in this component**, and it belongs in the
architecture *before* the judge does. It is also the cheapest thing here to build.

## 2. What counts as "load-bearing" — the taxonomy

Ordered by blast radius. The tiers map directly onto hard-fail vs. soft-fail.

### Tier 0 — Executable and embedded *(breaking these breaks money)*
`<script>` (external, keyed on `src`; inline, keyed on a hash of the normalized source) ·
`<noscript>` — **the classic tracking-pixel fallback**, trivially deleted by a model and invisible
to a human reviewer · `<iframe>`, `<object>`, `<embed>`, `<video>/<source>` ·
**tracking pixels dressed as content**: a bare `<img>` whose host is a known tracker
(`facebook.com/tr`, doubleclick, klaviyo, criteo, hotjar…) or whose dimensions are 1×1 — *these do
not look load-bearing; they are* · `<style>` blocks inside a description (rare, real, and if the
widget's CSS lived there, deleting it blanks the widget).

### Tier 1 — Mount points and hooks *(the "the app's JS can't find its node" class)*
Element **`id`s** — apps do `document.getElementById('judgeme_product_reviews')`; this is *the*
archetypal failure · **`data-*` attributes**, especially vendor-namespaced (Okendo's documented
widget is literally `<div data-oke-widget data-oke-reviews-product-id="…">` — the *attribute's
presence*, not any text, is the hook) · **vendor-namespaced classes** (`jdgm-*`, `yotpo`, `loox-*`,
`spr-*`, `stamped-*`), which must be distinguished from *prose* classes the rewrite is free to
churn · **custom elements** — any tag containing a hyphen; a cheap, exact, high-signal rule.

**And the sharpest trick in the report:** an `id` matters because *something points at it*. So the
check is not "does id X still exist" but "**do all of the original's intra-document references
still resolve**" — `href="#specs"`, `<label for>`, `aria-labelledby`, and, critically, **string
literals lifted out of the page's own inline scripts**: regex the original's inline JS for
`getElementById('…')` / `querySelector('…')` / `$('#…')`, promote those selectors into the manifest
as **obligations**, and assert each one still matches something in the rewritten tree. That
directly encodes *"the app's JavaScript can still find its mount point"* — **without a browser**,
deterministically, in milliseconds. It is the single highest-value check in the design and it
catches Ry's exact nightmare.

### Tier 2 — Non-HTML payloads riding inside the HTML *(invisible to a DOM parser)*
**WordPress shortcodes** `[foo attr="x"]` — must survive byte-exact; note that *visual editors
already mangle these in the wild*, so a language model will do worse ·
**Gutenberg block delimiters**, where HTML comments *are the structure*
(`<!-- wp:paragraph {"align":"center"} -->`) — strip them and the post stops being editable in the
block editor; parse them with WordPress's own block-serialization parser, never a regex ·
**page-builder markup** (Elementor `data-elementor-*`, WPBakery `[vc_row]`, Divi `[et_pb_*]`) ·
**template tokens** that leak into descriptions (`{{ product.metafields.… }}`, `%%MERGE%%`) ·
**HTML comments used as delimiters** (`<!-- BEGIN SIZE CHART -->`). **Treat every HTML comment as
load-bearing by default** — free to preserve, expensive to lose.

### Tier 3 — SEO, semantic, navigational
**JSON-LD** (`<script type="application/ld+json">`) — *parse* it, don't string-compare it; assert
the `@type` set and required properties survive. Losing Product/Offer/AggregateRating markup is a
silent SERP regression that surfaces three weeks later as a traffic drop — **the worst possible
failure shape, because nobody attributes it to pdpd** · microdata/RDFa (`itemprop`, `itemtype`) ·
the **link set**, especially affiliate links and links carrying tracking parameters (a dropped
affiliate link is directly lost revenue) · heading outline, spec tables, image `src`/`alt`/`srcset`
and `width`/`height` (dropping dimensions reintroduces layout shift).

### Tier 4 — Compliance, legal, factual *(linguistic, not structural)*
Prop 65 warnings, allergen and ingredient lists, dosage, CE/UKCA marks, warranty terms, MSRP
disclaimers, FTC affiliate disclosures, model and SKU numbers, certifications.

**This tier is categorically different**: it is *text*, and the rewrite is *allowed* to change
text. It cannot be defended by structural extraction. It is the one place a model earns its keep —
but as a **rule proposer**, not a gate (§5). Once a phrase is promoted to a protected-phrase rule,
it becomes deterministic and hard-failing like everything else.

### The policy sentence that makes the taxonomy work

> **Everything in the fragment is immutable except an explicit allowlist of what the model may
> change: the text inside prose text nodes, and the prose tags that wrap them. An entity the
> extractor cannot classify is _protected_, not ignored.**

That is **DOMPurify's allowlist machinery with the polarity inverted**. A sanitizer's default is
*unknown → delete*; ours must be **unknown → protect**. Same machinery, opposite failure direction —
sanitizers fail closed against attackers, and the preservation judge must fail closed **against our
own model**.

This inversion is what makes the judge survive contact with the future: **the apps that will break
your merchants' stores in 2027 do not exist yet, and no taxonomy written today enumerates them.**

## 3. Source-level is necessary; rendered is not optional

Parse with a **spec-compliant HTML5 parser** (`parse5`), never a regex over the string — because the
parser reproduces what the *browser* will do, and three site-breaking failures are visible only
there:

- **Unbalanced tags.** The model drops a `</div>` and the description swallows the rest of the
  theme's page. This is a site-breaker, and it's a parse-error check, not a diff.
- **Invalid nesting → foster parenting.** A `<div>` inside a `<p>` is *hoisted out* by the browser's
  parser to a different position in the tree. A string-level extractor sees the element and passes;
  the theme's CSS selector no longer matches, and the widget dies.
- **Duplicate IDs** introduced by the rewrite, so `getElementById` returns the wrong node.

But some failures exist **only at render time**, and they are the expensive ones:

| Rendered check | Catches |
|---|---|
| **Diff the set of outbound network requests, original vs. candidate** | **A pixel stopped firing.** Statically invisible. This is the highest-value rendered check and I'd build it before any screenshot comparison. |
| Diff the set of console/JS errors, failing on *new* third-party errors | An app initialized, called `getElementById`, got `null`, and **silently no-oped** — no error a human would ever see |
| `boundingBox().height > 0 && childElementCount > 0` on each known widget mount | The widget region collapsed to nothing |
| Scoped screenshot diff — **of a widget's bounding box, never the page** | Visual breakage. (A whole-page pixel diff on an intentional rewrite is 100% noise: text changes → reflow → everything moves.) |

**And a failure mode nobody expects: the platform itself.** The platform may mangle what our model
faithfully preserved — Shopify's admin editor strips custom elements even where the API round-trips
them intact. So the last check runs **after** the write: **read back what the platform actually
stored and re-run the manifest check against it.** If the platform ate the entity, pdpd must know
before the merchant does — and revert. This closes the loop Ry described at `[12:13]` ("before we
post and after we post") and it is the reason that instinct was right.

## 4. Making it affordable at bulk scale

The rendered tier costs seconds and infrastructure per page, and bulk runs touch thousands. The
resolution is **template clustering**:

> Compute a **structural signature** per product — the sorted multiset of manifest entity types plus
> a hash of the tag skeleton. A 40,000-SKU catalog collapses to somewhere around **10–40 distinct
> description templates**. **Render one representative per cluster, not one per product.**

That is the difference between 40,000 headless renders and about 25, and it is the most important
scaling decision in the component. Around it:

- **Canary head-of-batch** — the first ~1% of a bulk run renders before the remainder publishes;
  any failure halts the batch.
- Pages whose manifest contains **no Tier-0/Tier-1 entities** (pure prose, no apps) **skip the
  rendered tier forever**.
- **Re-render every cluster representative** when the theme changes, an app is installed or removed,
  or the rewrite prompt/model version changes.

The static tier — parse, extract, subset-assert, selector obligations, tree validity, JSON-LD, mask
round-trip — runs on **100% of publishes**, in milliseconds, at **zero token cost**. This is the
answer to Ry's *"we're going to have to optimize model use… so token use doesn't go out of control"*
`[19:58]`: **the safety check should be the cheapest thing in the pipeline, not the most expensive.**

## 5. Where the model *is* valuable

The model should **write the checker, not run the check**:

- **Rule authoring at onboarding — the big one.** Sample 100–300 of the merchant's descriptions and
  have a model *propose the store's protect-rules*: *"these `div.jdgm-widget` nodes are Judge.me —
  protect"*; *"this `<!--CONTENT_START-->` comment is a theme delimiter — protect"*; *"this recurring
  Prop 65 paragraph is legal text — promote to a protected phrase"*; *"`class="para-3"` is junk —
  free."* The output is a **reviewed, versioned config file**, executed deterministically forever
  after. **A human confirms once; the machine enforces a million times.** This is also, not
  incidentally, a beautiful onboarding moment: pdpd tells the merchant what's on their own pages.
- **Unknown-entity triage.** When the extractor meets something it can't classify, it defaults to
  *protect* and asynchronously asks a model to classify it — **cached by entity fingerprint**, so the
  same widget across 40,000 SKUs costs exactly one call.
- **Explanation and repair.** Turn a manifest delta into merchant-readable English and propose a
  patch. **The model proposes; the deterministic judge disposes** — the repaired output goes back
  through the gate and must pass on its own merits.
- **Tier-4 advisories** (a dropped allergen warning, an altered SKU, an invented claim) — shipped as
  an explicit **soft-fail, labelled as a model opinion**, never as a block.

**Never send full HTML to a judge model.** If a model touches a verdict at all, it sees the
*manifest delta* — a few hundred tokens — never the documents.

## 6. What blocks a publish, and what merely warns

**Hard fail — blocks the publish, never bulk-overridable:** any Tier-0 entity lost (script,
noscript, iframe, tracker pixel) · any id / custom element / vendor hook lost, or any **unresolved
selector obligation** · any shortcode, Gutenberg delimiter, template token, or HTML comment lost or
altered · any JSON-LD block lost or missing a `@type` it had · a malformed tree (unbalanced tags,
relocating nesting, duplicate IDs) · a missing or duplicated mask token · a removed
affiliate/tracking link · a missing protected phrase · **rendered:** a request that fired before and
doesn't now, a new third-party JS error, a widget region gone empty · **post-publish:** read-back
manifest fails → **auto-revert** · **any unclassifiable entity that was in the original and isn't in
the output — fail closed.**

**Soft fail — warns, one click to accept, logged:** a `data-*` or plain class dropped from a *prose*
element · an image or `alt` removed · heading outline or table changed · a plain outbound link
removed · reading-level or length deltas beyond a threshold · model-suspected factual or compliance
drift.

## 7. What the merchant sees when it fails

Not a validation error. A **Preservation Report** that names the *business consequence*:

> **Publish blocked — 3 of 412 products.** pdpd could not prove your apps survived the rewrite.
>
> **Nordic Wool Throw** — the new description is missing your **Judge.me reviews widget**. Your star
> ratings would disappear from this page.
> **Alpine Down Jacket** — the new description is missing your **Meta tracking pixel**. Conversions
> from this page would stop being attributed to your ads.
>
> [ **Fix automatically** ] [ **Edit** ] [ **Skip this product** — keeps your current description live ]

The rules for that surface, all of which matter:

- **Group by cause, not by product.** In a bulk run the same cause repeats — *"38 products: Loox
  gallery `<div>` lost."* One fix should apply to the whole cluster.
- **The batch does not stall.** Publish the passing products, hold the blocked ones, notify. Never
  all-or-nothing. (This is exactly Ry's *"review-before-apply bucket"* `[19:21]` — the research
  arrives at the same design independently, which is a good sign for it.)
- **"Publish anyway" exists, and is deliberately hostile**: per-product, behind a typed
  confirmation, attributed and logged. **Never a bulk button. Never a default.** A one-click bulk
  override on a hard fail is how you break sites at scale — the precise thing this component exists
  to prevent.
- **Show the evidence, not the verdict.** The original snippet, highlighted, with the proposed
  insertion point. Merchants trust what they can see. *(This is the one place a human-readable HTML
  diff belongs in the product — for eyes, not for gating.)*

## 8. The three things I'd argue hardest for

1. **Fence-and-mask before you judge.** The cheapest safety is the deletion that can't happen.
2. **Fail closed on unknown entities.** Unknown → protect. It's the only rule that survives the apps
   that don't exist yet.
3. **The publish veto is deterministic, forever.** The moment a model can say *"looks fine to me"*
   and a description goes live, pdpd has traded a provable guarantee for a probabilistic one — and
   has become exactly the tool Ry is afraid of building.

## Open questions this raises for Ry — ✅ both resolved (Ry, 2026-07-15)

> Ruled on the [Open-Questions Backlog](https://app.notion.com/p/39ec70e5c7b48110a326eb2c5122021c)
> task. Both went the safe way.

- ~~**Rendering the candidate without publishing it** — do we accept a hidden **canary product** per
  store?~~ **RESOLVED — NO. Never create a page, period.** Ry: *"stick to the never-create-a-page
  rule. The judge is looking at text and hyperlinks and media links for inconsistency, not
  pixel-perfect rendered comparisons."* This **narrows the judge's remit on purpose**: it is a
  **text / hyperlink / media-link preservation check, not a visual/DOM-rendering check** — so no
  rendered canary is needed, and the `innerHTML`-swap idea is moot too. The engineering-cost problem
  the canary was solving **disappears** because pixel-perfect rendering was never the job.
  - **Instead, an onboarding recommendation (not a pdpd action).** For a merchant whose PDP carries
    **invisible custom code (pixels, trackers, app blocks)**, pdpd **recommends they manually
    duplicate that product as a hidden test page** and try pdpd on it first — with **per-platform
    help docs** walking through duplicate-and-hide — while assuring them pdpd's **layered AI checks
    are built not to break those invisible things.** The duplication is always the *merchant's*
    optional-but-recommended act; **pdpd never creates the page.**
- ~~**Does the free tier run the judge?**~~ **RESOLVED — YES.** *"Yes the judge runs on free tier."*
  Consistent with [Q34/R2](../pre-planning/summaries/01-vision-and-core-concept.md#45-the-preservation-judge-pre-publish-integrity-check):
  in free mode it **warns** rather than gates, since there is no publish to block.

## Sources

Technique and prior art: [DOMPurify](https://github.com/cure53/dompurify) and its
[allowlist model](https://github.com/cure53/DOMPurify/wiki/Default-TAGs-ATTRIBUTEs-allow-list-&-blocklist) ·
[`wp_kses`](https://developer.wordpress.org/reference/functions/wp_kses/) ·
[parse5](https://www.npmjs.com/package/parse5) ·
[diffDOM](https://github.com/fiduswriter/diffDOM) ·
[@open-wc/semantic-dom-diff](https://open-wc.org/docs/testing/semantic-dom-diff/) ·
[htmldiff.js](https://github.com/tnwinc/htmldiff.js/) and [DaisyDiff](https://github.com/DaisyDiff/DaisyDiff) (for the human-facing diff) ·
[Playwright visual comparisons](https://playwright.dev/docs/test-snapshots) ·
[Percy DOM serialization](https://www.browserstack.com/docs/percy/advanced-snapshots/serialized-dom) ·
[Google structured data](https://developers.google.com/search/docs/appearance/structured-data) and the
[Rich Results Test](https://search.google.com/test/rich-results) ·
[web-auto-extractor](https://www.npmjs.com/package/web-auto-extractor) ·
[Gutenberg block serialization parser](https://developer.wordpress.org/block-editor/reference-guides/packages/packages-block-serialization-default-parser/) ·
[Okendo widget markup](https://docs.okendo.io/on-site/on-site-widgets/reviews-widget) ·
[Elementor breaking WooCommerce shortcodes](https://github.com/elementor/elementor/issues/33898) ·
[Shopify: `body_html` is not sanitized via API](https://community.shopify.com/c/technical-q-a/is-body-html-sanitized-in-products-api-for-example/td-p/1532765) ·
[Shopify admin editor strips tags](https://community.shopify.com/t/editor-has-started-stripping-html-tags-from-description/94808) ·
content-parity practice in CMS migrations ([Storyblok](https://www.storyblok.com/mp/cms-migration-guide)).

On LLM-as-judge reliability: the literature reports position, verbosity, and self-preference bias,
and finds that judge ensembles reduce variance without correcting systematic bias
([systematic review](https://www.researchgate.net/publication/406281480_LLM-as-a-Judge_A_Systematic_Literature_Review_on_Reliability_Bias_and_Meta-Evaluation_Frameworks),
[Braintrust on preferring deterministic evals where one exists](https://www.braintrust.dev/articles/what-is-llm-as-a-judge)).
**Treat the specific effect sizes in that literature as unverified** — the argument here does not
depend on them. It depends only on the asymmetry of the failure modes, which holds regardless.
