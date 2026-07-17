# Ingesting external sources — feasibility & legality (URLs · spreadsheets · PDFs)

| | |
|---|---|
| **Question** | [Q6](../pre-planning/summaries/02-external-source-context.md#13-open-questions--contradictions) — scoped in R1: can we reliably read manufacturer sources, and are we allowed to? |
| **Feeds** | Summary 02 [§4.2](../pre-planning/summaries/02-external-source-context.md#42-source-types--the-preference-order) (source types) and [§6](../pre-planning/summaries/02-external-source-context.md#6-data-platforms--integrations) (ingestion & legal posture). |
| **Companion** | [`external-source-group-rules-and-field-access.md`](external-source-group-rules-and-field-access.md) — *what the store lets us read & how we group*. This doc is *how we read the external source itself*. |
| **Status** | **Research.** Tooling prices/capabilities current as of 2025–2026, move fast — re-check at build. Graduated → [ADR 0004](../decisions/0004-external-source-ingestion-and-legal-posture.md). |
| **Written** | 2026-07-14 |

> ⚖️ **The legality section ([§4](#4-legal-posture--aggressive-but-defensible)) is informational
> only — not legal advice, and no substitute for a licensed attorney.** US scraping law is
> unsettled, fact-specific, and circuit-dependent; several cited cases are still in active
> litigation. Counsel must review pdpd's design and the user-attestation/indemnity flow before
> operating.

> R1 rulings this doc builds on: **buy, don't build** PDF reading; **spreadsheets & URLs
> preferred, PDFs accepted-but-judged**; **only user-provided sources** + a Terms **attestation**;
> **always self-rate-limit**; crawl **close to the legal line but stay legal**, hedged by the
> mandatory verified-store sign-in; **blocklist** social / search / marketplaces; two web-input
> shapes (exact URL → direct fetch; homepage → sitemap/search discovery).

> **⚠️ [REFINED — Ry, 2026-07-15]** Ry's answers on the [Open-Questions Backlog](https://app.notion.com/p/39ec70e5c7b48110a326eb2c5122021c)
> task move four things:
> 1. **No crawling — input shape (b) is dropped.** *"We're not going to crawl."* pdpd ingests a web
>    source **only as a single, user-attested exact product URL fetched directly.** No homepage
>    input, no sitemap parse, no search-within-domain, no discovery. This **moots the robots /
>    discovery / crawl-rate-limit analysis** in [§3](#3-web-ingestion-approaches)/[§4](#4-legal-posture--aggressive-but-defensible)
>    (kept below for the record); a homepage input is answered with *"give us the exact product URL,
>    or upload a spreadsheet/PDF."* pdpd still self-rate-limits the one fetch as courtesy.
> 2. **PDF vendor — my call (Ry deferred it):** anchor on **Docling** (free, permissive license) for
>    complex/scanned, **Mistral OCR** for priced bulk, and **pdfplumber** for the born-digital common
>    case; **avoid PyMuPDF** (AGPL) on the license-clean path. See [§7](#7-whats-decided-and-what-must-be-verified).
> 3. **Source-usability judge thresholds** are **post-prototype** — *"we can't give the judge too
>    many rules to start."* Ship a minimal gate, calibrate on real sources later.
> 4. **Terms attestation + indemnity** → tracked as a **GitHub issue**, with **placeholders left for
>    build 1** rather than drafted now.

---

## The summary, before the detail

- **PDFs are the weak link, and that's a design input, not a bug.** 2025 benchmarks are blunt:
  no tool reliably extracts genuinely complex catalog tables (merged/spanning/nested cells)
  ([Procycons benchmark](https://procycons.com/en/blogs/pdf-data-extraction-benchmark/)). So the
  ruling is right — **prefer structured sources (spreadsheet/URL), accept PDFs, and let a judge
  decide usability** rather than grind on a bad file. A verification layer is **load-bearing, not
  polish.**
- **The ingest stack that fits "buy, don't build":** cheap deterministic libs on the common case
  (**pdfplumber/PyMuPDF** for born-digital PDFs), **Docling** as the free ML workhorse for
  complex/scanned, **Mistral OCR** ($1–2 / 1,000 pages) as the commodity-priced bulk escalation —
  all fronted by a **source-usability judge**.
- **The legal center of gravity has moved.** The CFAA (criminal) is largely off the table for
  **public** data after *Van Buren*/*hiQ*; **facts** (price, SKU, MPN, specs) aren't copyrightable
  (*Feist*). The live exposure is **breach of Terms of Service** — and the single biggest
  risk-reducer is **staying logged-off** (a logged-off public fetch isn't a bound "user," which is
  how Bright Data beat Meta). pdpd's posture — user-attested single URL, honor robots for
  crawling, never log in, never evade, always rate-limit, facts-not-expression, no
  marketplaces/social — maps cleanly onto every favorable doctrine.

---

## 1. Source types & the preference order

| Source | Handling | Why |
|---|---|---|
| **Spreadsheet (CSV/XLSX)** | **Preferred.** Trivial to parse (standard libs), already structured. | Highest signal, near-zero extraction risk. |
| **URL (product page)** | **Preferred.** Direct fetch; prefer embedded structured data (schema.org Product JSON-LD). | Reliable when the page ships JSON-LD; see [§3](#3-web-ingestion-approaches). |
| **PDF** | **Accepted, judged.** Tiered extraction, source-usability gate. | *"Fine, but sometimes inaccurate for highly complex catalogs."* — verify or reject. |

The UI should **nudge toward spreadsheets/URLs and warn that complex PDFs may be imperfect**
(summary 02 §8), and pdpd's **source-usability judgment** rejects an unparseable source up front
(summary 02 §7).

---

## 2. PDF & spreadsheet extraction — tooling

**Spreadsheets** are trivial (CSV/XLSX libraries) — noted and dismissed as solved.

**PDFs** split on one hard line: classic libraries read the **text layer** (fast, cheap, accurate
on **born-digital** PDFs, but **fail entirely on scanned/image-only** catalogs); ML/OCR tools
handle scans at higher cost/latency ([Unstract 2026](https://unstract.com/blog/extract-tables-from-pdf-python/)).

### Options compared

| Tool | Type | Complex-table accuracy | Pricing | Scans? | Note |
|---|---|---|---|---|---|
| pdfplumber | OSS (MIT) | Moderate w/ per-layout tuning | Free | No | License-clean text-layer check |
| PyMuPDF/fitz | OSS (**AGPL**) | Moderate; fastest; `find_tables()`→markdown/pandas | Free (commercial lic. for SaaS) | No | AGPL — needs Artifex license in a proprietary product |
| Camelot | OSS (MIT) | Weak–moderate (~73%); lattice best w/ ruled lines | Free | No | Per-layout tuning |
| Tabula | OSS (MIT, Java) | Weak (~68%) | Free | No | Drags in a JVM |
| **Docling** (IBM) | OSS (MIT, ML) | **Best OSS — ~93.6% TableFormer; 97.9% cell in one test** | Free | **Yes** | ~10× slower (CV models); clean markdown/JSON |
| Marker | OSS (commercial-licensed) | Strong w/ `--use_llm` | Free < revenue cap; paid lic. | Yes | Check license before SaaS use |
| Unstructured | OSS + hosted | Moderate (~75% complex; column shifts) | Hosted $0.03/pg after 15k free | Yes (hi_res) | Good normalization JSON |
| **LlamaParse** | Hosted | Good capture, **weak cell placement** | ~$1.25/1k credits; 1–45 credits/pg | Yes | "100% data, 0% placement" on hard tables |
| **Mistral OCR 3/4** | Hosted | Strong OCR+layout, **flat rate** | **$2/1k (OCR3), $4/1k (OCR4); ½ w/ batch** | Yes | Price/accuracy leader for bulk |
| AWS Textract | Hosted | Solid tables/forms | Tables $0.015/pg (+Forms $0.05) | Yes | Pricey for tables at scale |
| Google Document AI | Hosted | Good, enterprise | Layout $10/1k; Form $30/1k | Yes | GCP overhead |
| Azure Doc Intelligence | Hosted | Strong (Layout API) | Read $1.5/1k; Layout $10/1k | Yes | Cell-span JSON |
| Reducto | Hosted | Among best for hard tables | ~$0.015–0.03/pg; 2× agentic | Yes | Marketed for complex tables |
| GPT-4o / Gemini / Claude | VLM | Good semantics, mis-placement risk | token-priced (not per-page) | Yes | Best as repair/fallback, not bulk |

Sources: [Procycons benchmark](https://procycons.com/en/blogs/pdf-data-extraction-benchmark/) ·
[Docling paper (arXiv)](https://arxiv.org/html/2501.17887v1) ·
[Mistral OCR 3](https://mistral.ai/news/mistral-ocr-3/) ·
[LlamaParse pricing](https://developers.llamaindex.ai/llamaparse/general/pricing/) ·
[Unstructured pricing](https://unstructured.io/pricing) ·
[Azure Doc Intelligence pricing](https://azure.microsoft.com/en-us/pricing/details/document-intelligence/) ·
["12 tools tested"](https://medium.com/@kramermark/i-tested-12-best-in-class-pdf-table-extraction-tools-and-the-results-were-appalling-f8a9991d972e).

### Recommended: a cheap, tiered, judge-gated pipeline

1. **Classify first (free):** pdfplumber (MIT, license-clean) checks for a text layer and does a
   first-pass table read — sorts born-digital vs scanned.
2. **Extract cheapest-capable-first:**
   - Born-digital, clean → **pdfplumber/PyMuPDF** (free).
   - Complex/borderless/scanned → **Docling** (best free ML, handles scans).
   - High volume where Docling's latency/hosting hurts → **Mistral OCR 3** at **$1–2/1k pages**
     (flat, complexity-independent). Azure Layout / Reducto are step-ups for hard segments.
3. **The judge step (the core of the ask):** score the extraction *usable / repair / reject* from
   cheap structural signals (ragged row lengths, cell-count variance, empty-cell ratio, a "price"
   column that isn't numeric, header-detection confidence) — these directly catch the benchmark
   failure modes (LlamaParse's mis-placement, Unstructured's column shifts). Optional one-pass
   small-LLM adjudication for the borderline band. **Route on the verdict:** pass → ingest; repair
   → escalate a tier; **reject → flag the source as low-quality and stop**, surfacing it for human
   review rather than ingesting garbage.

This uses only existing libs/low-cost APIs (no bespoke PDF agent), keeps median cost ~zero, caps
worst-case at commodity OCR rates, and concentrates engineering on the **judge/routing** — the
durable value.

---

## 3. Web ingestion approaches

### The three classes

| Dimension | Direct fetch + parse | Headless browser (self-hosted) | Hosted scraping API |
|---|---|---|---|
| Marginal cost/page | **Lowest** (own bandwidth) | Low $, high infra/ops | Highest ($0.0002–$0.016+/req) |
| Fixed/ops cost | Minimal | High (RAM-heavy fleet, proxies) | Minimal (vendor-run) |
| JS rendering | None (raw HTML; relies on JSON-LD/embedded JSON) | Strong | Strong (paid option) |
| Anti-bot | Weakest | Partial (you run stealth+proxies) | **Strongest** (unlock engines) |
| Maintenance | Low core / moderate per-site selectors | **Highest** self-hosted | **Lowest** |
| Best for | JSON-LD-rich PDPs, cooperative sites, **single attested URL** | JS-heavy sites you fully control | Protected/varied catalogs, low-ops |

Key e-commerce fact: PDPs commonly embed **schema.org Product JSON-LD** (`name`, `sku`, `price`,
`availability`) in a `<script type="application/ld+json">` block — the highest-signal,
lowest-effort target, parseable without a browser. Content extractors (**Trafilatura** best for
English, **Readability** best multilingual — [SIGIR 2025](https://maurelf.users.greyc.fr/docs/conferences/SIGIR_2025_paper_1968.pdf))
are the fallback, though they lose accuracy on non-article pages like PDPs.

**Hosted-API pricing** (current, for the escalation tier):

| Vendor | Unit | Representative cost | Note |
|---|---|---|---|
| **Firecrawl** | credits (~1/page) | 1 basic; ~5 JS-stealth/`extract` | LLM-ready markdown; `map` endpoint (§below) ([pricing](https://www.firecrawl.dev/pricing)) |
| **ScrapingBee** | credits w/ multipliers | 1 basic · 5 JS · 25 prem+JS · 75 stealth | ~5 realistic floor ([KB](https://help.scrapingbee.com/en/article/credit-system-explained-1h2ackp/)) |
| **Bright Data — Web Unlocker** | per 1k success | **$1.5/1k** PAYG → $1.3/1k | Strongest anti-bot; pay only for success ([pricing](https://brightdata.com/pricing/web-unlocker)) |
| **Zyte** | per success, per-site tier | HTTP $0.13–1.27/1k; browser $1.01–16.08/1k | Auto-picks cheapest method; failures free ([docs](https://docs.zyte.com/zyte-api/pricing.html)) |
| **Apify** | compute units | ~$0.5–5 / 1k pages | Prebuilt actor marketplace ([WCC](https://apify.com/apify/website-content-crawler)) |

### The two input shapes (the R1 ruling, grounded)

**(a) Exact product URL → single direct fetch, no crawl.** The merchant attests "this is the
product." One GET; extract in priority order: **Product JSON-LD** → platform JSON (Shopify
`/products/{handle}.json`, `__NEXT_DATA__`) → DOM/content-extractor fallback. A single
user-attested URL isn't gated by robots (robots governs crawling/discovery, not a user naming one
page). Escalate to a hosted render/unlock API **only** when the direct fetch returns a JS shell
with no embedded data or a bot wall — pay per-failure, not per-request. Keeps 90%+ of single-URL
fetches free.

**(b) Homepage / broad input → locate the product** (this *is* discovery → honor robots +
rate-limit):
1. **On-site search JSON endpoint** (narrowest/cheapest) if the merchant gave a name/SKU — Shopify
   `/search/suggest.json`, Algolia/Searchspring/Searchanise `/suggest` patterns.
2. **robots.txt → sitemap index → product sitemap** for canonical PDP URLs, ranked by `lastmod`
   ([sitemap best practices](https://similar.ai/guides/xml-sitemaps-ecommerce/)).
3. **Firecrawl `map`** (1 credit, returns the site URL list with a `search` filter) as the managed
   shortcut — present the merchant a **candidate-URL picker** so a human confirms the exact PDP
   before the deep fetch ([Firecrawl Map](https://docs.firecrawl.dev/features/map)).

The chosen URL's deep fetch always falls back to case (a).

### Recommendation
Default to **direct fetch + parse** for user-attested single URLs (cheapest, best JSON-LD yield),
with **Zyte or Firecrawl** as the cost-effective render/unlock fallback and **Bright Data Web
Unlocker** reserved for the hardest anti-bot — paid per-failure. For homepage inputs, **on-site
search → sitemap → Firecrawl `map`**, always with a human confirming the candidate PDP.

---

## 4. Legal posture — "aggressive but defensible"

**(Informational, not legal advice — see the banner.)** Each design element maps to a specific
doctrine.

**The landscape in three sentences.** The **CFAA** (criminal) barely reaches **public** data after
*Van Buren* (2021) — liability turns on a technical "gates-up-or-down" test, not on purpose or ToS
([SCOTUS opinion](https://www.supremecourt.gov/opinions/20pdf/19-783_k53l.pdf)); *hiQ v. LinkedIn*
confirmed public scraping likely isn't a CFAA violation — **but hiQ ultimately *lost* on breach of
contract** ($500k + permanent injunction), the sin being **fake accounts and a binding
ToS** ([9th Cir.](https://cdn.ca9.uscourts.gov/datastore/opinions/2022/04/18/17-16783.pdf),
[Privacy World](https://www.privacyworld.blog/2022/12/linkedins-data-scraping-battle-with-hiq-labs-ends-with-proposed-judgment/)).
**Facts** — price, SKU, MPN, dimensions — are **not copyrightable** (*Feist*), so raw catalog data
extraction dodges copyright and can even invoke a **copyright-preemption shield** against ToS
claims (*X v. Bright Data*, still being litigated).

**The decisive fact is logged-off vs. logged-in.** *Meta v. Bright Data* (2024): a scraper
collecting **public** data while **logged off** is **not a bound "user"** under the ToS — no
breach; Meta dropped the case
([Farella](https://www.fbm.com/publications/major-decision-affects-law-of-scraping-and-online-data-collection-meta-platforms-v-bright-data/)).
**Clickwrap** (accepted at signup) binds; **browsewrap** (footer link) usually doesn't. Logging in
is what turned hiQ and BrandTotal into contract breachers.

### pdpd's posture → doctrine

| Design element | Why it reduces risk | Doctrine |
|---|---|---|
| **Single user-provided URL; user attests legal right** | Shifts authorization onto the party with the data relationship; pdpd acts as a neutral tool on the user's own/authorized data; creates a good-faith record + indemnity seam | Authorization framing (*Van Buren* "gates") |
| **Honor robots.txt for discovery/crawling** | Cheapest, most legible good-faith signal; weighs against injunctions | robots as good-faith evidence |
| **Direct single-fetch of the attested URL even if robots disfavors bots** | One user-initiated fetch ≈ a browser request, not a crawl; robots isn't law and isn't a DMCA measure | robots not legally binding |
| **Never disguise the bot; never evade a hard block; surface blocks honestly** | Evasion/fake accounts is the fact pattern that sinks scrapers (*hiQ*, *BrandTotal*); honest failure stays on the "gate down, we stopped" side | anti-evasion; CFAA/DMCA circumvention |
| **Never log in / stay logged-off** | Avoids forming clickwrap; keeps pdpd outside the "user"-bound ToS — how Bright Data won | logged-off ≠ bound user |
| **Always rate-limit** | A throttled request causes no server impairment — defeats trespass-to-chattels and the "server burden" injunction narrative | trespass-to-chattels harm element |
| **Extract facts, minimize copying expression** | Facts uncopyrightable (*Feist*); enables the preemption shield; avoid wholesale copy of original descriptions/images | *Feist*; copyright preemption |
| **No marketplaces / social / search engines** | These are the litigious, clickwrap-gated, competitor-sensitive, anti-bot-aggressive properties | enforcement pattern (§5) |

**The verified-store hedge (pdpd-specific).** Because a merchant **must sign into their real store
to use pdpd at all** (mandatory on every tier — summary 01 R2), pdpd's access reads as a
legitimate merchant enriching their own catalog from supplier data, not anonymous scraping. It
strengthens the good-faith and authorization framing — though it does not, by itself, immunize
pdpd from a third party's contract/IP claim.

**Residual risks (flag for counsel):** conspicuous browsewrap a court enforces, or clickwrap the
*user* accepted whose duties flow to the tool; a "public-looking" URL that's actually gated (flips
toward CFAA); **EU/UK targets** carry a *sui generis* **database right over pure facts** that a
US fact-extraction defense doesn't answer; copying **original descriptions/images** still infringes;
and the law is **moving** (X v. Bright Data amended claims survived Nov 2024; 2025 AI-era suits).

---

## 5. The source blocklist

**Never accept social media, search engines, Amazon or other marketplaces as sources**, enforced
at the input boundary. Rationale: these are exactly the **clickwrap-gated, aggressively-anti-bot,
competitor-sensitive** properties (LinkedIn, Meta, X, Amazon, Google) whose ToS are enforced and
whose anti-bot walls invite circumvention claims — the highest-risk targets, removed entirely.
They're also the wrong data: marketplace listings are derivative resellers, not the manufacturer's
authoritative catalog.

---

## 6. Legal-workaround help-doc copy (when a source is blocked)

When ingestion hits a wall, tell the user plainly **it's the target site's security blocking the
request** — pdpd did not fail — and offer the **legal** options only, then stop:

- **Become an authorized dealer.** Manufacturers give dealers access to proprietary catalogs,
  dealer portals, and data feeds. This is the cleanest path to authoritative data and removes the
  access problem at the root.
- **Export and upload.** Print/export the restricted pages or catalog URLs to a **spreadsheet or
  PDF** and upload them to pdpd as a source — which routes into the preferred structured-source
  path (§1) and sidesteps the block entirely.

No evasion techniques, no anti-bot workarounds, are offered beyond these.

---

## 7. What's decided, and what must be verified

**Decided in R1 (recorded in summary 02):** buy don't build; spreadsheet/URL preferred, PDF judged;
user-provided + attestation; **always rate-limit**; blocklist social/search/marketplaces.

**Decided 2026-07-15 (Ry, on the backlog task):**
- **No crawling.** A web source is a **single user-attested exact product URL, direct-fetch only** —
  no discovery. Input shape (b) is dropped; homepage inputs are answered by asking for the exact URL
  or an upload. (This is why *"honor robots for discovery"* no longer appears above — there is no
  discovery.)
- **PDF vendor (Claude's call):** **Docling** (free, permissive) for complex/scanned, **Mistral
  OCR** ($1–2/1k) for priced bulk, **pdfplumber** for born-digital; **avoid PyMuPDF (AGPL)** on the
  license-clean path. Confirm accuracy on representative complex catalogs at build.
- **Terms attestation + indemnity** → a **GitHub issue**, **placeholders in build 1** (drafted with
  counsel then), not now.
- **Source-usability judge thresholds** → **post-prototype.** Start with a minimal gate; *"we can't
  give the judge too many rules to start."* Calibrate structural signals on real sources once the
  prototype is usable.

**Still to verify on real stores before the spec locks:**
1. **PDF extraction accuracy** on representative complex manufacturer catalogs, to confirm the
   Docling/Mistral/pdfplumber routing above holds up.
2. **Direct-fetch coverage** — how often a single attested product URL yields clean structured data
   (JSON-LD/platform JSON) vs. needing a render/unlock escalation, so the per-failure cost is known.

---

## Sources

- **PDF tooling:** [Procycons benchmark](https://procycons.com/en/blogs/pdf-data-extraction-benchmark/) · [Docling (arXiv)](https://arxiv.org/html/2501.17887v1) · [Mistral OCR 3](https://mistral.ai/news/mistral-ocr-3/) · [LlamaParse pricing](https://developers.llamaindex.ai/llamaparse/general/pricing/) · [Azure Doc Intelligence](https://azure.microsoft.com/en-us/pricing/details/document-intelligence/) · [Unstract guide](https://unstract.com/blog/extract-tables-from-pdf-python/)
- **Web ingestion:** [SIGIR 2025 extractor benchmark](https://maurelf.users.greyc.fr/docs/conferences/SIGIR_2025_paper_1968.pdf) · [Firecrawl pricing](https://www.firecrawl.dev/pricing) / [Map](https://docs.firecrawl.dev/features/map) · [ScrapingBee credits](https://help.scrapingbee.com/en/article/credit-system-explained-1h2ackp/) · [Bright Data Web Unlocker](https://brightdata.com/pricing/web-unlocker) · [Zyte pricing](https://docs.zyte.com/zyte-api/pricing.html) · [Apify WCC](https://apify.com/apify/website-content-crawler)
- **Legality:** [Van Buren (SCOTUS)](https://www.supremecourt.gov/opinions/20pdf/19-783_k53l.pdf) · [hiQ 9th Cir.](https://cdn.ca9.uscourts.gov/datastore/opinions/2022/04/18/17-16783.pdf) / [consent judgment](https://www.privacyworld.blog/2022/12/linkedins-data-scraping-battle-with-hiq-labs-ends-with-proposed-judgment/) · [Meta v. Bright Data](https://www.fbm.com/publications/major-decision-affects-law-of-scraping-and-online-data-collection-meta-platforms-v-bright-data/) · [X v. Bright Data (Skadden)](https://www.skadden.com/insights/publications/2024/05/district-court-adopts-broad-view) / [Jan-2025 status](https://blog.ericgoldman.org/archives/2025/01/catching-up-on-the-heavyweight-scraping-battle-between-x-and-bright-data-guest-blog-post.htm) · [Southwest v. Kiwi](https://www.proskauer.com/blog/southwest-airlines-wins-injunction-barring-travel-site-from-scraping) · [Feist (Justia)](https://supreme.justia.com/cases/federal/us/499/340/) · [browsewrap/clickwrap](https://secureprivacy.ai/blog/clickwrap-vs-browsewrap-agreements-understanding-enforceability-legal-considerations) · [EU database right](https://europa.eu/youreurope/business/running-business/intellectual-property/database-protection/index_en.htm) · [robots.txt legal weight](https://www.datawebot.com/learn/robots-txt-legal-considerations-web-scraping)

**Reminder: the legality analysis is informational, not legal advice, and the law is unsettled and
moving. Have qualified counsel review before operating.**
