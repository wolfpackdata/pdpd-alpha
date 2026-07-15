# What breaks when you write a product description — Shopify, WooCommerce, BigCommerce

| | |
|---|---|
| **Question** | [Q17](../pre-planning/summaries/01-vision-and-core-concept.md#publishing--safety) — assigned to Claude in editing round 1: *"you research this question on your own, and think like a customer who is afraid of breaking 3rd party code on their PDP."* |
| **Companion** | [`preservation-judge-technique.md`](preservation-judge-technique.md) — *how* to check. This document is *what* to check, per platform. |
| **Status** | Research. Several claims are **unverified and must be tested on the test storefronts** — [§6](#6-what-must-be-tested-empirically-before-we-ship) is that list, and it is not optional. |
| **Written** | 2026-07-13 |

> *"It's crucial that PDPD not interfere with that code or it is just brutal for the client and we
> will get terrible reviews and we will break sites."* — Ry, `[11:18]`

---

## The summary, before the detail

The fear is well-founded, but **the danger is not mostly where the recording assumed it was**, and
the biggest hazard on two of the three platforms is not "we broke their code" at all.

**Three failure families, in order of how much damage they do:**

| | Failure | Where it bites |
|---|---|---|
| **F1** | **The silent no-op.** pdpd writes, the API returns `200`, pdpd reports success — and the storefront **does not change**, because the page renders from somewhere else entirely. | All three platforms. **The most likely failure, and the one that destroys trust fastest**, because it is invisible to us and obvious to the merchant. |
| **F2** | **The layout bomb.** The description field *is* the page layout (Divi, WPBakery), and rewriting it **deletes the merchant's entire product page**. | WooCommerce. Catastrophic, unrecoverable, and it looks exactly like the disaster in `[11:18]`. |
| **F3** | **The transport eats it.** The platform's own API or editor destroys markup **even when pdpd changes nothing**. | WooCommerce (severely — see below). Shopify and BigCommerce only via their *admin editors*, not their APIs. |

**And a fourth we introduced ourselves:** on BigCommerce the description renders **unescaped**, so a
model that hallucinates a `<script>` into a description ships **executable JavaScript to every
shopper**. The preservation check has to run in **both directions** — nothing load-bearing lost,
*and* nothing executable gained. I had not been thinking of our own output as a threat. It is one.

**The good news, and it is real:** the modern platforms have been moving third-party apps *out* of
merchant content for years. Shopify now requires App Store apps to use theme app extensions and is
blocking ScriptTag injection; BigCommerce routes pixels through Script Manager; both platforms'
review widgets mount against **theme-owned** anchors. So the *classic* nightmare — "our rewrite
deleted their reviews widget" — is **less common than it was**, and shrinking. The residue is real
but bounded, and it is detectable.

**The bad news:** the *silent* failures (F1) are the common case, they are not what Ry was afraid
of, and none of them are prevented by careful HTML handling. They are prevented only by **checking
where the page actually renders from, before we ever write.** That check does not exist in the
vision as recorded. It has to.

---

## 1. Shopify

### The API is safer than Shopify's own admin editor

This inverts the naive assumption and it matters.

- **The Admin API does not appear to sanitize `body_html` / `descriptionHtml`.** Script tags
  round-trip intact. Shopify's own bug-bounty policy confirms the permissiveness is deliberate:
  *"At Shopify we allow merchants to use HTML in their store descriptions… We do not consider this
  a vulnerability."*
  ([bug bounty criteria](https://www.shopify.com/bugbounty/criteria);
  [community: is body_html sanitized?](https://community.shopify.com/c/technical-q-a/is-body-html-sanitized-in-products-api-for-example/td-p/1532765))
  **Unverified in one respect:** Shopify publishes *no* sanitizer specification. Absence of stated
  sanitization is not a guarantee of none. → [§6](#6-what-must-be-tested-empirically-before-we-ship)
- **The admin rich-text editor *does* sanitize, aggressively.** It is TinyMCE with *"content
  filtering logic that automatically corrects the formatting of HTML"*, and it has been documented
  mangling custom elements into `data-sanitized-` attributes.
  ([rich text editor](https://help.shopify.com/en/manual/shopify-admin/productivity-tools/rich-text-editor);
  [community 94808](https://community.shopify.com/t/editor-has-started-stripping-html-tags-from-description/94808))

**Consequence:** editing through pdpd is genuinely *safer* than a merchant editing by hand — a real
selling point. But a merchant who later opens a pdpd-edited product in admin and hits **Save** may
mangle our output, **and blame us**. pdpd should hash what it wrote so it can prove what happened.

### The mandatory rules

- **GraphQL only.** New public apps submitted to the App Store since **April 2025 must use the
  GraphQL Admin API**. ([changelog](https://shopify.dev/changelog/starting-april-2025-new-public-apps-submitted-to-shopify-app-store-must-use-graphql))
- **Write `descriptionHtml`, never `description`.** GraphQL's `description` is **tag-stripped
  plaintext**. Writing through it would destroy every piece of markup on the page.
- **Never request `write_themes`.** It requires a Shopify-granted exemption, and it flatly
  contradicts the never-touch-the-CSS constraint. Theme access is **`read_themes`, read-only** —
  and reads are unrestricted. ([Asset legacy](https://shopify.dev/docs/apps/build/online-store/asset-legacy))
- **Never use the ScriptTag API.** Being blocked; theme app extensions are the sanctioned path.
  ([blocking script tags](https://shopify.dev/docs/apps/build/online-store/blocking-script-tags))
- **Never write HTML into a `rich_text_field` metafield.** That type is a **proprietary JSON AST**,
  not HTML — no `<div>`, no `<table>`, no `<script>`, no classes, no `data-*`. It is lossy by
  construction and cannot round-trip app markup. `multi_line_text_field` is the de facto "HTML
  metafield." ([data types](https://shopify.dev/docs/apps/build/custom-data/metafields/list-of-data-types))
- **Never write to a metafield namespace another app owns.** Metafield writes are **blind upserts**
  keyed on namespace+key — no compare-and-swap. ([manage metafields](https://shopify.dev/docs/apps/build/metafields/manage-metafields))

### What actually lives in Shopify descriptions

App mount points pasted in by merchants (Kiwi Sizing's `<div id="KiwiSizingChart" data-product-id …>`
is documented and typical), widget embed codes (Elfsight's install guide literally says *"get to the
HTML editor of the Description… paste the installation code there"*), `<iframe>` video embeds,
custom elements, spec tables — **and, the sharpest one, apps that _parse the description as their
data source_**: tabs apps *"recognize any specific Heading in your Product description text as tabs
header, and all the text till the next heading will be considered as that tab content."*
([Easy Tabs](https://nexusmedia-ua.com/blogs/easytabs-faq/how-to-add-tabs-to-my-product-page);
[Kiwi Sizing](https://developers.kiwisizing.com/docs/app-integration);
[Elfsight](https://help.elfsight.com/article/140-how-to-add-elfsight-widget-to-shopify-website))

**That last one is a category the technique research didn't anticipate.** The *heading structure is
an app's schema.* An "improve this description" rewrite that helpfully renames `<h2>Specifications</h2>`
to `<h2>Tech specs</h2>` silently **renames or destroys a product tab**. When a tabs app is
installed, the ordered sequence of headings is load-bearing and changing it needs explicit consent.

### The silent no-op: page builders

If the merchant uses **Shogun, PageFly, GemPages, Zipify, or Replo**, the PDP may render from a
builder-generated template that never reads the description field. pdpd writes, `200 OK`, **nothing
changes**.

And **Shogun may be worse than a no-op.** Its docs describe its "Existing layout" mode as adding a
drop zone in *"the product description area"*, and state plainly: *"The 'Main' dropzone **is** what's
known as the theme's product description."*
([Shogun](https://getshogun.com/help/en/articles/2195315-what-s-the-difference-between-an-existing-and-custom-product-layout))
If that content really persists into `body_html`, then **a pdpd write destroys the merchant's
Shogun-built page** — and Shogun may then clobber ours back on its next publish. **This is
unverified and it is the single largest unresolved risk on Shopify.** Until it is tested on a live
Shogun store, **pdpd must refuse to publish to Shogun-built products.**

**The gate that prevents all of this:** resolve the product's `templateSuffix`, read the published
theme's template via `themeFiles` (`read_themes` — unrestricted), and **confirm the template
actually renders the description**. If it doesn't, refuse and say so.

### Two hazards nobody named

- **The 64 KB ceiling.** Shopify's editor enforces *"a hard limit of 64 KB"*. Whether the API
  enforces the same is unverified — but a truncated write is a destroyed description, so pdpd must
  enforce the lower of the two.
- **Translations.** Shopify ties every translation to a **digest of the source content**. **Every
  description write silently marks every translation of that product, in every locale, as
  `outdated`.** ([manage translated content](https://shopify.dev/docs/apps/build/markets/manage-translated-content))
  A merchant running six locales will discover this the hard way after their first bulk run. pdpd
  must warn — loudly — before touching a product with translations.

---

## 2. WooCommerce — the ugly one

**Headline: WooCommerce's REST API has no safe read-modify-write path for product descriptions.**
This is not an AI problem. It is a **transport** problem, and it exists before a single token is
generated.

### F3 — the transport eats content, even when we change nothing

Two facts, both verified in WooCommerce's own source:

**On read**, `GET /wc/v3/products/<id>` defaults to `context=view`, which returns the description
with **shortcodes already executed** and `wpautop` already applied. The bug report naming the hazard
is from WooCommerce's own tracker: *"Notice the shortcodes were parsed already… **Parsing the
shortcodes makes it hard to update a description based on the current value.**"*
([woocommerce#20344](https://github.com/woocommerce/woocommerce/issues/20344))

> A naive read → rewrite → write cycle therefore **replaces a live shortcode with a frozen snapshot
> of its rendered output.** The size chart stops updating. The quote form stops submitting. The
> related-products grid freezes on whatever four products happened to render at read time.
> **Mitigation is mandatory and simple: always read with `?context=edit`.**

**On write**, the products controller pipes the payload through `wp_filter_post_kses()` —
**unconditionally, with no `unfiltered_html` capability check**, for every user including
administrators.

```php
$product->set_description( wp_filter_post_kses( $request['description'] ) );
```

That means `<script>`, `<iframe>`, `<style>`, `<form>`, `<input>`, `<embed>`, `<svg>`, `<canvas>`
and every non-`data-` custom attribute are **stripped on the way in — even if pdpd sends back the
original bytes unchanged.** The issue has been open since 2015 and is still open.
([woocommerce#8090](https://github.com/woocommerce/woocommerce/issues/8090),
[woocommerce#40538](https://github.com/woocommerce/woocommerce/issues/40538),
[#18244: embed tag disappears](https://github.com/woocommerce/woocommerce/issues/18244))

**The consequence is stark and it decides a product rule:** if a merchant's existing description
contains an ad `<iframe>` or a third-party `<script>`, **the WooCommerce REST API cannot write that
description back losslessly. Not even unchanged. Not ever.** pdpd must detect this at snapshot time
and **refuse to touch the product**, rather than "preserve" content it is structurally incapable of
preserving. That single rule prevents Ry's nightmare on WooCommerce outright.

Worse still, there is a documented case where a WC REST update **stripped HTML from a description
field that was not even included in the request**
([woocommerce#41240](https://github.com/woocommerce/woocommerce/issues/41240) — proven on
categories, **unverified on products, and top of the test list**).

**One genuinely good thing:** WooCommerce forces `context=edit` on the *response* to a create or
update — so **the PUT response body is the raw stored value.** pdpd gets an exact
"what-I-sent vs. what-was-stored" diff **free, on every write**. That is the strongest verification
primitive on any of the three platforms and it should be non-optional.

### F2 — the layout bomb

On WooCommerce, **the description field may _be_ the page**:

| Builder | Where the layout lives | Writing the description does… |
|---|---|---|
| **Divi 4** | `[et_pb_section]` shortcodes **in `post_content`** | **Destroys the entire product page.** |
| **Divi 5** | `divi/*` blocks **in `post_content`** | **Destroys the entire product page.** |
| **WPBakery** | `[vc_row]` shortcodes **in `post_content`** | **Destroys the entire product page.** |
| **Elementor** (product built with it) | `_elementor_data` postmeta (JSON) | **Nothing.** Silent no-op — Elementor discards `post_content` on render. |
| **Elementor** (Theme Builder template only) | description still in `post_content` | **Works normally.** The safe case. |
| **Beaver Builder** | `_fl_builder_data` postmeta | Nothing visible — *and* destroys the merchant's deactivation fallback copy. |

Sources: [Elementor data structure](https://developers.elementor.com/docs/data-structure/) ·
[Elementor `apply_builder_in_content`](https://github.com/elementor/elementor/blob/main/includes/frontend.php) ·
[Beaver Builder data storage](https://docs.wpbeaverbuilder.com/beaver-builder/developer/how-to-tips/data-storage/) ·
[Divi 4/5 storage](https://www.respira.press/docs/builders/divi)

The precedent that should frighten us most is a plugin that **never intended to touch the layout,
destroying the layout** — Rank Math support, explaining why merely editing SEO fields wrecked a
customer's page: *"the Visual Composer elements which are stored as HTML can break when the same
page is saved via another editor, as each editor handles the HTML content in a different manner."*
([support thread](https://wordpress.org/support/topic/editing-rank-math-settings-in-post-issue/))
**That is exactly pdpd's risk profile.**

**Note the two Elementor modes fail in opposite directions**, and the distinction is *per product*,
not per site: `_elementor_edit_mode == 'builder'` on the product post means `post_content` is dead.
pdpd must check per product.

### The other landmines

- **Shortcodes must survive byte-exact.** A curly quote, an entity-encoded bracket, or a `wpautop`
  `<p>` inserted inside the brackets turns a working shortcode into **literal text shown to
  customers** — documented in the wild. ([WPBakery shortcodes rendering as text](https://wordpress.org/support/topic/wpbakery-page-builder-visual-composer-shortcodes-not-processed/))
- **Shortcodes in descriptions break advertising feeds**: *"The plugin stops working properly when
  Shortcodes appear in product descriptions… Then the products do not synchronize with Google
  Merchant."* ([Google for WooCommerce](https://wordpress.org/support/topic/shortcodes-remove/))
  This is Ry's *"advertising they run on their site"* fear, made concrete.
- **Gutenberg blocks.** WooCommerce disables the block editor for products *by default*, so most
  stock stores are plain HTML — **but** merchants force it on, WooCommerce's own New Product Editor
  uses blocks, and Divi 5 writes blocks. Overwrite block-delimited `post_content` with plain HTML
  and the content is **silently demoted to a Classic block**: it still renders, so nothing *looks*
  broken, but every block attribute is destroyed and the merchant can no longer edit their page
  with the controls they built it with. And a core contributor documents outright **silent erasure**
  of unrecognized blocks, *"even from unrelated edits in separate blocks."*
  ([gutenberg#38922](https://github.com/WordPress/gutenberg/issues/38922))
- **Never send `meta_data` on a product write.** The WC API happily accepts it, and it is a loaded
  gun pointed at `_elementor_data` (which corrupts on double-escaping), `_fl_builder_data`
  (serialized PHP), and every ACF key row. Send `description` / `short_description` and **nothing
  else**.
- **Auth is coarse.** WooCommerce keys are **method-scoped, not field-scoped**: a Read/Write key can
  delete every product and every order in the store. There is no way to narrow it via the API.
  **Tell merchants that honestly** — the constraint is pdpd's own discipline, not the platform's
  permission model. Bind the key to a **Shop Manager**, not an Administrator, to reduce blast
  radius.
- **CSS:** there is no API that returns the site's rendered CSS. **Fetch the public product page and
  parse its stylesheets** — no auth, exact fidelity, works on any theme. (Also the right answer on
  BigCommerce; see below.)

---

## 3. BigCommerce

### Our own output is the threat

Cornerstone renders the description through an **unescaped triple-stache Handlebars expression**
(`{{{ }}}`), which lands raw in the server-rendered HTML — and **browsers execute inline scripts in
the initial document**.
([Cornerstone `description.html`](https://github.com/bigcommerce/cornerstone/blob/master/templates/components/products/description.html))

> **A hallucinated `<script>` in a description ships executable JavaScript to every shopper on that
> page.** The preservation check must therefore assert not only that nothing load-bearing was
> *lost*, but that **no `<script>`, `on*` handler, or `javascript:` URL was _gained_** that wasn't
> in the original manifest. Preservation and injection-prevention are the same check, run in both
> directions.

### F1 — the silent no-op, in its nastiest form: multi-storefront

BigCommerce supports **per-channel and per-locale overrides of the product description**, and those
overrides **supersede the global catalog value**.
([MSF product basic information](https://docs.bigcommerce.com/developer/docs/admin/catalog-and-inventory/msf-international-enhancements/product-basic-information))

So: pdpd writes the global `description` via REST. The API returns `200`. The storefront the merchant
is looking at has an override, so **it does not change** — while a *different* channel, one the
merchant wasn't looking at, **silently does**. pdpd must enumerate channels and check for overrides
**before treating that field as the source of truth**.

Other silent-no-op routes on BigCommerce: **Page Builder widgets** supplying the body copy from a
theme region; **custom Stencil themes** that simply don't render `{{{product.description}}}`;
**headless storefronts** (Catalyst) that source PDP copy from a CMS instead; and **Shogun**, which —
as on Shopify — may either write into the description or inject around it. **Unverified, and it
decides whether Shogun is a clobber risk or a no-op risk.**

### There is no undo. pdpd *is* the backup.

BigCommerce does not version product content. *"BigCommerce backs up its platform — not your store."*
([Rewind](https://rewind.com/blog/backups-for-bigcommerce-faq/)) The merchant threads asking whether
a deleted description can be recovered all end the same way. And the legacy CSV importer has an
**"Ignore blank values"** checkbox that, when unchecked, **deletes the data behind every blank field
in the file** — a catastrophe merchants have already lived through.
([BigCommerce docs](https://support.bigcommerce.com/s/article/Editing-Existing-Products-via-Import))

**This upgrades pdpd's version control from a feature to a safety mechanism.** The pristine original
must be stored **before the first write**, or nobody has it. It also means pdpd is, incidentally,
selling something merchants on this platform genuinely lack.

### The mechanics worth knowing

- **The API does not appear to sanitize on write** — the strongest evidence being that BigCommerce's
  *own* WordPress plugin had to ship a fix so that *"`script` and `style` tag contents are not
  displayed in product description."* They wouldn't have needed that if the platform stripped them
  on the way in. Real BigCommerce descriptions contain scripts and styles.
  ([bigcommerce-for-wordpress CHANGELOG](https://github.com/bigcommerce/bigcommerce-for-wordpress/blob/master/CHANGELOG.md))
- **The control panel WYSIWYG destroys what the API preserves** — years of merchant threads about it
  stripping iframe attributes and corrupting scripts. Same story as Shopify: **pdpd is safer than
  their own admin.**
- **Metafields, not custom fields, for pdpd's own data.** Custom fields cap at ~250 characters, are
  merchant-visible and merchant-editable, and are rendered by themes. Metafields hold **65,535
  characters**, and with `permission_set: app_only` they are **invisible to the storefront, invisible
  in the admin, and unwritable by any other app** (a 403 is enforced by `owner_client_id`). That is
  exactly the property the pristine-original backup needs. **Budget the 250-metafields-per-resource
  cap** — don't store one metafield per revision.
  ([metafields](https://docs.bigcommerce.com/developer/api-reference/rest/admin/catalog/products/metafields/update-product-metafield))
- **SEO fields have two traps.** `meta_keywords` is an **array**; `search_keywords` is a
  **comma-separated string** — and `search_keywords` is **not an SEO field at all**, it drives
  *internal site search*. Rewriting it degrades the merchant's on-site search and will never show up
  in an SEO audit. Don't touch it. And **blanking a field is not a no-op**: an empty `page_title`
  falls back to the product name, an empty `meta_description` to the store default.
- **Don't request theme-modify scope.** Read the CSS from the **public storefront** instead — no
  auth, exact fidelity, works headless. Asking a merchant for a theme-*modify* permission for a tool
  that promises never to touch themes is indefensible in an app listing.

---

## 4. The cross-platform pattern

Three platforms, one shape:

1. **Every platform's API is more faithful than its own admin editor.** Shopify's TinyMCE, and
   BigCommerce's WYSIWYG, both mangle HTML that their APIs preserve. **WooCommerce inverts this** —
   its *API* is the destructive one. That inversion is the single most important platform difference
   in this document.
2. **On every platform, the description field may not be where the page comes from.** Page builders,
   theme templates, channel overrides, headless CMSs. **A `200 OK` proves nothing.**
3. **No platform gives you undo.** pdpd is the backup, on all three.
4. **Third-party apps are migrating *out* of description fields** (theme app extensions, Script
   Manager) — the classic breakage is receding, and the *silent* failures are what's left.

**Which produces the rule the vision was missing:**

> **Before pdpd is allowed to publish to a product, it must prove that the field it is about to
> write is the field the storefront actually renders.** Fetch the live page, find a distinctive
> n-gram of the current description in the rendered HTML. If it isn't there, **refuse to publish and
> tell the merchant why.**

That check is cheap, it is platform-agnostic, it needs no special scope, and it prevents the most
likely failure on all three platforms. **It belongs in v1.**

## 5. The unified gate

Ordered as it should execute. Anything marked **BLOCK** stops the publish.

**Stage 0 — Can we even operate on this product?** *(per product, cached per store)*
1. **Render-source probe:** does the live page contain the current description? **BLOCK** if not. *(F1)*
2. **Builder detection:** Divi/WPBakery shortcodes or `divi/*` blocks in the content → **BLOCK, permanently** — the description *is* the layout. *(F2)*
3. **Builder detection:** Elementor/Beaver postmeta on *this product* → **BLOCK** — the write would be invisible. *(F1)*
4. **Shogun** (Shopify/BigCommerce) → **BLOCK** until its storage behavior is empirically settled.
5. **Channel/locale override** (BigCommerce) → **BLOCK** until every channel is enumerated.
6. **Transport-survivability check** (WooCommerce): does the original contain anything `wp_kses` will
   eat (`<script>`, `<iframe>`, `<style>`, `<form>`, custom non-`data-` attributes)? → **BLOCK**.
   *We cannot write this back losslessly even unchanged, so we must not touch it.* *(F3)*
7. **Idempotence canary** (WooCommerce, per store): read raw → write identical bytes → read raw. Not
   byte-identical? **This store's transport is lossy — do not publish to it.**

**Stage 1 — Snapshot.** Store the pristine original **before any write**, verified by read-back.
**BLOCK if the backup can't be proven.** (BigCommerce: an `app_only` metafield. Everywhere: pdpd's
own version store.) *There is no platform undo. If this fails, the publish is unrecoverable.*

**Stage 2 — The manifest check**, per [`preservation-judge-technique.md`](preservation-judge-technique.md):
extract load-bearing entities from the original, assert every one survives, and assert the tree still
parses. Platform additions:
- **Shortcodes byte-exact**, and **shortcode count must not decrease** (Woo).
- **Block delimiters preserved and balanced**; zero delimiters where the original had them →
  **BLOCK** (Woo).
- **Heading sequence unchanged** where a tabs app is installed — *the headings are the app's schema*
  (Shopify).
- **Nothing executable gained** — no new `<script>`, `on*`, or `javascript:` (BigCommerce, but apply
  everywhere).
- **Size ceiling** — 64 KB (Shopify; unverified elsewhere).

**Stage 3 — Write, then verify what actually landed.** Re-read the stored value and re-run the
manifest check against it. **Auto-revert on mismatch.** (Woo gives this free: the PUT response *is*
the raw stored value. Shopify and BigCommerce need an explicit re-read.) *This is the loop Ry
described at `[12:13]`, and it turns out to be even more necessary than he knew — because the
platform itself is one of the things that can eat the content.*

**Stage 4 — Tell the merchant what else this touched.** Not blocking, but not optional:
**translations went stale** (Shopify), **the Google/Meta feed will resync from this description**
(all three), and **editing this product in the platform's own admin may mangle what pdpd wrote**.

## 6. What must be tested empirically before we ship

The research is honest about its limits, and these are the load-bearing unknowns. **Each is a job for
the [test storefronts](../test-sites/00-overview.md), and several are blocking.**

| # | Question | Why it's blocking |
|---|---|---|
| 1 | **Does the Shopify Admin GraphQL API sanitize `descriptionHtml`?** Fuzz `<script>`, `<iframe>`, `on*`, `<style>`, SVG, custom elements, comments — per API version. | Every preservation guarantee on Shopify rests on the answer. |
| 2 | **Does the BigCommerce Catalog API sanitize `description`?** Same fuzz. | Same. If it strips on write, our guarantee is a lie. |
| 3 | **Does Shogun's "Existing layout" content persist into the description field** (Shopify *and* BigCommerce)? | Decides whether Shogun stores are a **clobber** risk or a **no-op** risk. Largest unresolved risk in the report. |
| 4 | **Does a WooCommerce REST update strip HTML from a description field that wasn't in the request?** (Proven on categories; unverified on products.) | If yes, pdpd can damage a field it never sent. |
| 5 | **Does `wp_kses` survive `<!-- wp: -->` block delimiters intact**, or does it entity-mangle the attribute JSON? | Decides whether pdpd can safely touch any block-built Woo product at all. |
| 6 | **Is Shopify's 64 KB description limit enforced by the API, or only the editor?** Bytes or characters? | A truncated write is a destroyed description. |
| 7 | **Is a BigCommerce `PUT` genuinely partial** — are omitted fields left untouched? | Widely assumed. Not worth taking on faith when the downside is a wiped price. |
| 8 | **What fraction of real catalogs actually carry app markup in the description?** Measure it across the test storefronts. | Tells us how much of this machinery is load-bearing vs. defensive. The theme-app-extension migration means the answer may be reassuringly low — **and that would be worth knowing before over-building.** |

**Nothing here should be guessed.** Every one of these is a half-day on a test store, and each one
converts an assumption into a fact before it can become an incident.

## 7. What this changes about the plan

- **A render-source probe must exist before the first publish.** It is not in the vision as recorded,
  and it prevents the most likely failure on all three platforms.
- **pdpd will have to refuse some merchants.** Divi and WPBakery stores cannot be safely edited via
  the description field, and Woo products carrying scripts or iframes cannot be written back at all.
  **Refusing loudly is the product working correctly** — and it is a far better story than breaking
  a store. It also argues that the **free read-only tier is more than a pricing tier**: for these
  merchants, copy-to-clipboard is the *only* safe way pdpd can ever help them. That is a much better
  answer than "unsupported."
- **The preservation check runs in both directions** — nothing load-bearing lost, nothing executable
  gained.
- **Version control is a safety mechanism, not a feature.** No platform offers undo. The pristine
  original must be stored before the first write.
- **The heading structure can be an app's schema.** "Improve this description" must not silently
  rename a merchant's product tabs.
