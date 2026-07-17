# 0004 — External-source ingestion: buy-not-build stack, single attested URL, no crawling

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-15 |
| **Deciders** | Ry |
| **Source** | [`../research/external-source-ingestion-feasibility-and-legality.md`](../research/external-source-ingestion-feasibility-and-legality.md) · [summary 02 §4.2 / §6](../pre-planning/summaries/02-external-source-context.md) |

> ⚖️ **The legal posture here is informational, not legal advice.** US scraping / terms-of-service
> law is unsettled and fact-specific. Counsel must review the ingestion design and the user
> attestation/indemnity flow before operating — tracked in [#8](https://github.com/wolfpackdata/pdpd-alpha/issues/8).

## Context

To power the external-source feature, pdpd must read manufacturer material from **spreadsheets,
product URLs, and catalog PDFs** and judge whether a source is usable. Ry's constraints: *"we are
not building a PDF-reading agent"*; prefer structured sources; be honest with the user when a
source can't be read; and stay legal while getting *"as close to the legal line as everyone else
does with Python anyway,"* hedged by the fact that pdpd only operates behind a **mandatory
verified-store sign-in** (a legitimate merchant reading supplier data).

Two forces shaped the final posture. PDF extraction of genuinely complex catalog tables is
unreliable across all tooling (a design input, not a bug), so a usability judge is load-bearing.
And the legal center of gravity for public data has moved: CFAA is largely off the table after
*Van Buren* / *hiQ*, facts aren't copyrightable (*Feist*), and the live exposure is breach of
Terms — where the single biggest risk-reducer is **staying logged-off and never evading**.

## Decision

**Buy, don't build the ingest stack; ingest only user-provided sources; and do not crawl.**

- **Source preference:** spreadsheets (CSV/XLSX) and product URLs are **preferred**; PDFs are
  **accepted but judged** — a source-usability gate rejects an unparseable source up front rather
  than grinding on it.
- **PDF tooling (Ry deferred the pick to Claude):** **pdfplumber** for born-digital PDFs,
  **Docling** (free, permissive license) as the ML workhorse for complex/scanned, **Mistral OCR**
  (~$1–2 / 1,000 pages) as the priced bulk escalation — all fronted by the usability judge.
  **Avoid PyMuPDF** (AGPL) on the license-clean path.
- **Web ingestion — no crawling.** A web source is a **single, user-attested exact product URL,
  fetched directly** (Product JSON-LD → platform JSON → DOM fallback), with a per-failure escalation
  to a hosted render/unlock API only when a fetch returns a bot wall or JS shell. **A homepage or
  broad input is not ingested** — pdpd asks for the exact product URL or a spreadsheet/PDF upload.
  There is no sitemap parse, no search-within-domain, no discovery of any kind. pdpd still
  **self-rate-limits** the one fetch as courtesy.
- **Legal posture:** **only user-provided sources**; a **Terms attestation** requires the user to
  represent they may legally use that source; **never log in to the target, never evade**; a
  **source blocklist** of social media, search engines, and marketplaces (Amazon et al.). On a
  block, tell the user plainly it is the target site's security and link help-doc **legal
  workarounds** only: become an authorized dealer for proprietary catalogs, or export/print
  restricted pages to spreadsheet/PDF and upload.

## Alternatives considered

| Option | Why not |
|---|---|
| Build a first-party PDF/scraping engine | Out of scope by Ry's explicit ruling and a poor use of effort — mature low-cost tools exist, and PDF table extraction is unreliable regardless of who builds it. |
| Crawl/sitemap-discover a homepage input to find the product | Removed by Ry: *"we're not going to crawl."* Discovery is the part of scraping law with the most exposure (robots, "bound user," rate abuse). Requiring an exact attested URL or an upload collapses the legal question to "fetch the one page the merchant named." |
| Log in / bypass anti-bot to reach gated catalogs | Logging in makes pdpd a bound "user" of the target's Terms — the exact posture that loses. Gated catalogs are handled by the help-doc workarounds (authorized-dealer access, export-and-upload). |
| Ingest any source the user pastes, no attestation | The attestation + verified-store sign-in are the whole legal hedge; without them pdpd carries the legality risk instead of the user. |

## Consequences

**What this buys us.** A cheap, mostly-free ingest path on the common case; a legal posture that
maps cleanly onto the favorable doctrines (public facts, logged-off, user-attested, no evasion);
and a usability judge that fails bad sources fast instead of producing garbage.

**What it costs us.** pdpd cannot ingest a manufacturer homepage for the user — they must supply
an exact URL or an upload, which is slightly more friction. Complex PDFs may still be rejected as
unusable (by design).

**What it makes harder to change later.** The "single attested URL, no crawl" boundary is a
deliberate legal line; loosening it (e.g. adding discovery) would reopen the whole robots/ToS
analysis and should require counsel. The PDF vendor choice, by contrast, is swappable behind the
usability-judge interface.

## Revisit when

Counsel materially changes the risk assessment; a chosen PDF/render vendor's pricing or
capability shifts (re-check at build — this market moves fast); or real usage shows the
no-homepage-input rule blocks a common, legitimate flow that can't be served by an upload.
**Build-time work still required** (research doc §7): finalize the Terms attestation + indemnity
language with counsel ([#8](https://github.com/wolfpackdata/pdpd-alpha/issues/8), placeholders
for build 1); confirm PDF extraction accuracy on representative complex catalogs; and calibrate
the source-usability thresholds **post-prototype** (start minimal — *"we can't give the judge too
many rules to start"*).
