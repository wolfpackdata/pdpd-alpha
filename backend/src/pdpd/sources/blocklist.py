"""The source blocklist — social, search, and marketplace hosts refused *without* fetching.

ADR 0004: pdpd never ingests from social media, search engines, or marketplaces. These are not
"manufacturer sources"; fetching one is the posture ADR 0004 rejects. The refusal is decided from
the **host alone**, before any outbound request — so a blocklisted URL costs zero network and the
target's servers never see pdpd. On a block, the honest remedy is a *legal workaround*
(authorized-dealer access, or export/print → upload) — never "try again" or "log in".

The list is intentionally small and suffix-matched on the base domain, so ``m.facebook.com`` and
``www.amazon.com`` both trip (any subdomain of a listed base). It is **not** exhaustive — it matches
listed bases only, so a country-TLD variant (``amazon.co.uk``) or an unlisted host is not caught
here; the **no-crawl + no-login** posture, not this denylist, is the real protection. It exists to
turn the obvious wrong inputs into an honest, actionable refusal rather than a fetch.
"""

from __future__ import annotations

from pdpd.sources.interface import IngestOutcome, ReasonCode, Workaround
from pdpd.sources.urls import registrable_suffix_match, url_host

#: Social-media hosts (public profiles/pages are not manufacturer catalog sources).
_SOCIAL: frozenset[str] = frozenset(
    {
        "facebook.com",
        "instagram.com",
        "tiktok.com",
        "twitter.com",
        "x.com",
        "linkedin.com",
        "pinterest.com",
        "reddit.com",
        "youtube.com",
        "snapchat.com",
        "threads.net",
        "tumblr.com",
    }
)

#: Search engines (a results page is discovery, the exact thing ADR 0004 forbids).
_SEARCH: frozenset[str] = frozenset(
    {
        "google.com",
        "bing.com",
        "duckduckgo.com",
        "yahoo.com",
        "yandex.com",
        "baidu.com",
        "ecosia.org",
        "brave.com",
    }
)

#: Marketplaces (Amazon et al.) — third-party listings, aggressive anti-bot, and ToS that the
#: single-attested-URL posture is designed to stay away from.
_MARKETPLACE: frozenset[str] = frozenset(
    {
        "amazon.com",
        "ebay.com",
        "etsy.com",
        "walmart.com",
        "aliexpress.com",
        "alibaba.com",
        "temu.com",
        "wish.com",
        "target.com",
        "wayfair.com",
        "shein.com",
    }
)

#: category → (reason code, the two legal workarounds the client offers). Ordered so the most
#: specific concept wins if a host somehow sat in two sets (it does not today).
_CATEGORIES: tuple[tuple[frozenset[str], ReasonCode], ...] = (
    (_SOCIAL, ReasonCode.BLOCKLISTED_SOCIAL),
    (_SEARCH, ReasonCode.BLOCKLISTED_SEARCH),
    (_MARKETPLACE, ReasonCode.BLOCKLISTED_MARKETPLACE),
)

#: The workarounds attached to *every* blocklist refusal — ADR 0004's only sanctioned remedies.
BLOCKLIST_WORKAROUNDS: tuple[Workaround, ...] = (
    Workaround.AUTHORIZED_DEALER_ACCESS,
    Workaround.EXPORT_OR_PRINT_AND_UPLOAD,
)


def blocklisted_reason(url: str) -> ReasonCode | None:
    """The blocklist :class:`ReasonCode` for ``url``'s host, or ``None`` if not blocklisted.

    Host-only and suffix-matched on the registrable domain: subdomains (``m.``, ``www.``, a store
    subdomain) and country TLDs (``amazon.co.uk``) all match their base. Pure and network-free —
    this is the check that must run *before* any fetch.
    """
    host = url_host(url)
    if not host:
        return None
    for hosts, reason in _CATEGORIES:
        if registrable_suffix_match(host, hosts):
            return reason
    return None


def blocklist_outcome(url: str):
    """Return ``(IngestOutcome.REFUSED, reason, workarounds)`` if blocklisted, else ``None``.

    The convenience the ingest orchestrator calls: a truthy return means *refuse now, do not fetch*.
    """
    reason = blocklisted_reason(url)
    if reason is None:
        return None
    return (IngestOutcome.REFUSED, reason, BLOCKLIST_WORKAROUNDS)


__all__ = ["blocklisted_reason", "blocklist_outcome", "BLOCKLIST_WORKAROUNDS"]
