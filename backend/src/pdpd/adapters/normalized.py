"""The normalized model — the only currency that crosses the adapter interface.

ADR 0001 makes the platform a plugin: everything above an adapter speaks the normalized
product/PDP model (spec 03), never a platform's object shape. These frozen value objects are
that currency. An adapter's job is precisely to translate its platform's raw shapes into
these types on the way in, and mapped-field payloads back out — nothing else in pdpd ever
sees a ``gid://shopify/...`` id or a GraphQL connection.

Nothing here imports SQLAlchemy or the ORM: these are transport value objects, deliberately
independent of persistence (the ORM ``Pdp`` in :mod:`pdpd.db.models.catalog` is the *stored*
identity; a :class:`CatalogItem` is what an adapter *yields*).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

# --- shared scalars ------------------------------------------------------------------------


class ConnectionScope(StrEnum):
    """The two connection scopes pdpd ever requests (spec 03 §1)."""

    READ = "read"
    WRITE = "write"


class PdpField(StrEnum):
    """The pdpd-side fields a mapping can target (spec 03 §2).

    ``title_readonly`` names where the title is *read* from — it is never a write target
    (hard constraint 2: pdpd never writes the title).
    """

    DESCRIPTION = "description"
    BULLETS = "bullets"
    SEO_DESCRIPTION = "seo_description"
    TAGS = "tags"
    MEDIA = "media"
    TITLE_READONLY = "title_readonly"


#: The pdpd fields that are writable. ``title_readonly`` is excluded by construction — a
#: mapped payload targeting it is refused by every adapter (hard constraint 2).
WRITABLE_FIELDS: frozenset[PdpField] = frozenset(
    {
        PdpField.DESCRIPTION,
        PdpField.BULLETS,
        PdpField.SEO_DESCRIPTION,
        PdpField.TAGS,
        PdpField.MEDIA,
    }
)


class MediaKind(StrEnum):
    """The two media kinds v1 models (spec 03 §3)."""

    IMAGE = "image"
    YOUTUBE_LINK = "youtube_link"


@dataclass(frozen=True)
class Money:
    """A currency amount. Revenue is exchanged as ``(amount, currency_code)`` — never a bare
    float — so the normalized model never loses the platform's currency (spec 03 §10)."""

    amount: str  # decimal string, mirroring platform Money scalars — no float rounding
    currency_code: str  # ISO-4217, e.g. "USD"


# --- auth ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class OAuthGrant:
    """The input to a connect flow: the consent a user just completed.

    In the real adapter this carries the authorization code and requested scopes; the mock
    carries the account the user consented as (so the identity check has something to
    verify) and the scopes the consent screen granted.
    """

    scope: ConnectionScope
    consenting_email: str
    granted_scopes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConnectionGrant:
    """The output of a connect flow (spec 04 §1 ``connect_read`` / ``connect_write``).

    ``identity_email`` is the authenticating identity pdpd verifies against the store account
    *before* the connection is stored — a grant whose identity fails that check is never
    persisted (spec 03 §1). The adapter returns the identity; it does not decide.
    """

    scope: ConnectionScope
    identity_email: str
    granted_scopes: tuple[str, ...]
    token: str  # the access token the caller will hand to the secrets seam (never inlined in a row)


# --- catalog & product ---------------------------------------------------------------------


@dataclass(frozen=True)
class CatalogItem:
    """One row of a paged catalog read — the omnibox identifiers, nothing heavier (spec 04 §1
    ``list_catalog``)."""

    platform_product_id: str
    platform_variant_id: str | None
    sku: str | None
    upc: str | None
    parent_id: str | None
    title: str | None
    url: str | None


@dataclass(frozen=True)
class CatalogPage:
    """A resumable page of catalog items. ``next_cursor`` is ``None`` at the end (spec 04 §1)."""

    items: tuple[CatalogItem, ...]
    next_cursor: str | None


@dataclass(frozen=True)
class DiscoveredMetafield:
    """A metafield/custom field the platform *offers* (spec 04 §2, ADR 0003).

    Discovery populates the mapping picker; it is **not** read into use. pdpd reads and writes
    a metafield only once the user maps it (``field_mapping`` row). ``address`` is the
    platform-neutral handle a mapping stores (e.g. ``"namespace.key"``).
    """

    address: str
    name: str | None
    type: str | None
    description: str | None


@dataclass(frozen=True)
class NormalizedMedia:
    """A media item in normalized terms (spec 03 §3).

    ``position`` mirrors the platform's ordering; ``is_primary`` marks the primary slot —
    which pdpd never writes (hard constraint 4). pdpd-added media is always append-position,
    never primary.
    """

    platform_media_id: str
    kind: MediaKind
    url: str
    alt: str | None
    position: int
    is_primary: bool


@dataclass(frozen=True)
class NormalizedProduct:
    """A full product read (spec 04 §1 ``read_product``).

    Carries the mapped-readable fields, the *discovered* (offered, not used) metafields, the
    media list with positions, and the template signal — all in normalized terms.
    """

    platform_product_id: str
    identifiers: CatalogItem
    description_html: str | None
    seo_title: str | None
    seo_description: str | None
    tags: tuple[str, ...]
    # Taxonomy the catalog-dimensions agent enumerates (spec 01 §2.4, spec 03 §2) — product
    # type and vendor/brand, normalized off the platform's own fields.
    product_type: str | None
    vendor: str | None
    template_signal: str | None  # e.g. Shopify ``template_suffix`` ("pagefly")
    media: tuple[NormalizedMedia, ...]
    discovered_metafields: tuple[DiscoveredMetafield, ...]
    #: The collections/categories this product is a member of, normalized to their names — the
    #: last taxonomy dimension spec 01 §2.4 enumerates (issue #80). A platform surfaces it only when
    #: :attr:`Capabilities.surfaces_collection_membership` is declared; the tuple is empty otherwise
    #: (and empty, too, for a product genuinely in no collection). Shopify maps its ``collections``
    #: connection here; BigCommerce maps its ``category_names`` (its category semantics, ADR 0003).
    #: Defaulted so a construction site that predates the field yields "no membership", never a
    #: fabricated one.
    collections: tuple[str, ...] = ()


@dataclass(frozen=True)
class PublicPage:
    """A plain GET of the rendered public page (spec 04 §1 ``read_public_page``)."""

    url: str
    status_code: int
    html: str


@dataclass(frozen=True)
class ThemeCss:
    """Theme stylesheet(s), read-only (spec 04 §1 ``read_theme_css``).

    ``available`` is ``False`` when the platform won't serve the CSS — the signal to fall back
    to the upload path. pdpd never *writes* theme/CSS assets (hard constraint 3): there is no
    write counterpart to this type anywhere in the interface.
    """

    available: bool
    stylesheets: tuple[str, ...]  # stylesheet bodies, in cascade order


# --- writes --------------------------------------------------------------------------------


@dataclass(frozen=True)
class MappedFieldWrite:
    """One mapped-field write instruction (spec 04 §1 ``write_fields``).

    Only fields the user has mapped ever appear here, and ``field`` is drawn from
    :data:`WRITABLE_FIELDS` — an adapter refuses ``title_readonly`` (hard constraint 2).
    ``platform_address`` is the mapping's stored platform target (a native field or a
    metafield ``namespace.key``).
    """

    field: PdpField
    platform_address: str
    value: str


@dataclass(frozen=True)
class StoredField:
    """What the platform reports it actually stored for one field — the read-back input
    (spec 04 §1 ``write_fields`` returns "what the platform stored")."""

    field: PdpField
    platform_address: str
    stored_value: str


@dataclass(frozen=True)
class WriteResult:
    """The result of a field-scoped write: the stored values, for the read-back check."""

    stored: tuple[StoredField, ...]


@dataclass(frozen=True)
class MediaUpload:
    """A media blob to append to the merchant's library (spec 04 §1 ``upload_media``)."""

    kind: MediaKind
    content_hash: str  # the blob's content address (spec 03: blobs addressed by hash)
    filename: str | None = None
    alt: str | None = None


@dataclass(frozen=True)
class MediaUploadResult:
    """The appended media item. Always append-position, never primary (hard constraint 4)."""

    platform_media_id: str
    position: int
    is_primary: bool  # invariant: always False


# --- reports -------------------------------------------------------------------------------


class ReportWindow(StrEnum):
    """The report windows pdpd reads (spec 03 §6: trailing 30/90/365)."""

    DAYS_30 = "30d"
    DAYS_90 = "90d"
    DAYS_365 = "365d"


#: The canonical KPI names the normalized report model carries (spec 03 §6, spec 04 §1). A
#: platform's ``capabilities().kpi_set`` and a read's ``supplied_kpis`` are always drawn from
#: this set — so "never a KPI the platform did not declare" is checkable against a fixed
#: vocabulary, not free-form strings. Revenue and units are the connection-proof primitives;
#: traffic and conversion are the richer KPIs a thin platform omits (the F2 shape).
REPORT_KPIS: frozenset[str] = frozenset({"revenue", "units", "traffic", "conversion_rate"})


@dataclass(frozen=True)
class ReportRow:
    """A per-SKU report row (spec 04 §1 ``read_reports``).

    ``revenue`` and ``units`` are the connection-proof primitives (the 90-day revenue-by-SKU
    proof). The optional KPIs are present only where the platform's ``capabilities()`` declares
    them — a thinner platform leaves them ``None`` and the proof degrades per the F2 ladder.
    """

    sku: str
    revenue: Money | None
    units: int | None
    traffic: int | None
    conversion_rate: float | None


@dataclass(frozen=True)
class ReportResult:
    """Report rows plus the KPI set the platform actually supplied for this read.

    ``report_id`` is the identity of the platform report this read came from — the **source
    report** every ingested observation records for provenance (spec 03 §6). It is the key that
    makes ingestion idempotent per (SKU, window, source report) and restatement-aware: a report
    that changes between reads (a late platform restatement) carries a *new* ``report_id``, so the
    mirror gains a fresh snapshot without any prior row being mutated. ``None`` means the platform
    served no report for this window (absent — never zero-filled).
    """

    window: ReportWindow
    rows: tuple[ReportRow, ...]
    supplied_kpis: frozenset[str]
    report_id: str | None = None


# --- rule resolution (ADR 0003) ------------------------------------------------------------


class PredicateKind(StrEnum):
    """The platform-neutral group-rule predicate set pdpd owns (ADR 0003, spec 03 §7)."""

    BRAND = "brand"  # brand / vendor
    TAG = "tag"
    TITLE_CONTAINS = "title_contains"
    URL_CONTAINS = "url_contains"
    PRODUCT_TYPE = "product_type"
    IDENTIFIER = "identifier"  # MPN / UPC / GTIN / SKU


@dataclass(frozen=True)
class RulePredicate:
    """A platform-neutral predicate the adapter resolves via the platform's filter API.

    pdpd owns the rule and re-evaluates it as the catalog grows (ADR 0003) — the adapter only
    translates one predicate into a platform query and returns matching normalized ids.
    """

    kind: PredicateKind
    value: str


@dataclass(frozen=True)
class RuleResolution:
    """The normalized product ids a predicate currently matches (re-resolved at run time)."""

    predicate: RulePredicate
    matched_product_ids: tuple[str, ...]


# --- webhooks ------------------------------------------------------------------------------


class WebhookTopic(StrEnum):
    """Catalog-change topics that keep the identifier index and rule caches fresh (spec 04 §1)."""

    PRODUCT_CREATE = "product.create"
    PRODUCT_UPDATE = "product.update"
    PRODUCT_DELETE = "product.delete"


@dataclass(frozen=True)
class WebhookSubscription:
    """A confirmed subscription to a topic."""

    topic: WebhookTopic
    subscription_id: str


@dataclass(frozen=True)
class WebhookEvent:
    """A verified, normalized catalog-change event (the output of handling a raw delivery)."""

    topic: WebhookTopic
    platform_product_id: str


# --- capability declaration ----------------------------------------------------------------


class RateLimitModel(StrEnum):
    """How a platform meters API calls — drives the per-store budget seam."""

    CALLS_PER_SECOND = "calls_per_second"
    LEAKY_BUCKET = "leaky_bucket"  # Shopify's cost-based model
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Capabilities:
    """The static self-declaration (spec 04 §1 ``capabilities()``).

    This is how the product degrades per platform *without* ``if platform ==`` scattered
    upstream: callers branch on declared capability, not on the platform name.
    """

    platform: str
    api_version: str
    kpi_set: frozenset[str]  # which report KPIs this platform can supply
    metafield_semantics: str  # a short handle describing discovery/read/write semantics
    #: The platform's **native** field addresses — every ``platform_address`` that names a
    #: first-class product field rather than a metafield/custom field. This is the authoritative
    #: answer to "is this address a metafield?", and it is *declared*, not guessed: several
    #: platforms carry dotted native addresses (Shopify's ``seo.description``), so a
    #: "contains a dot" heuristic mislabels them. Callers that gate on metafield-ness (ADR 0003's
    #: no-metafields-by-default rule) must consult this set, never a shape heuristic.
    native_addresses: frozenset[str]
    rate_limit_model: RateLimitModel
    supports_proof_query: bool  # 90-day revenue-by-SKU proof natively?
    supports_theme_css_read: bool  # theme-read; failure → upload fallback
    write_scopes: tuple[str, ...]  # the write surfaces — never a theme-write scope
    media_append_only: bool  # invariant across pdpd: always True
    #: Whether :meth:`read_product` yields per-product collection membership
    #: (:attr:`NormalizedProduct.collections`). A caller that wants collections as a taxonomy /
    #: bucket dimension gates on this, never on the platform name (ADR 0001, issue #80). Defaulted
    #: ``False`` so a platform that has not implemented the read declares no membership rather than
    #: an empty one that reads like "no collections here".
    surfaces_collection_membership: bool = False
    #: Whether the platform maintains any collection membership **server-side and dynamically** —
    #: a rule-based set that auto-updates as the catalog changes (Shopify smart collections). Only
    #: Shopify has this; BigCommerce categories are static per-product assignments, and WooCommerce
    #: has no saved dynamic set at all (ADR 0003). Declared, so a caller reasons about freshness
    #: from the capability. Cannot be ``True`` without ``surfaces_collection_membership`` — a
    #: platform that surfaces no membership cannot surface a dynamic one.
    dynamic_collection_membership: bool = False


__all__ = [
    "ConnectionScope",
    "PdpField",
    "WRITABLE_FIELDS",
    "MediaKind",
    "Money",
    "OAuthGrant",
    "ConnectionGrant",
    "CatalogItem",
    "CatalogPage",
    "DiscoveredMetafield",
    "NormalizedMedia",
    "NormalizedProduct",
    "PublicPage",
    "ThemeCss",
    "MappedFieldWrite",
    "StoredField",
    "WriteResult",
    "MediaUpload",
    "MediaUploadResult",
    "ReportWindow",
    "REPORT_KPIS",
    "ReportRow",
    "ReportResult",
    "PredicateKind",
    "RulePredicate",
    "RuleResolution",
    "WebhookTopic",
    "WebhookSubscription",
    "WebhookEvent",
    "RateLimitModel",
    "Capabilities",
]
