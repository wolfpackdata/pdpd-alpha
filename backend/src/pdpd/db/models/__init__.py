"""The M0 core ORM models (spec 03).

Importing this package registers every model on ``Base.metadata`` — which is why
``migrations/env.py`` imports it, so Alembic autogenerate has the full target metadata. Only
the M0 core tables live here; M1+ tables (catalog_dimensions, css_template, wip_state,
media_item, judge_report, bulk_*, metrics_*, credit_ledger, sources, contexts, notification)
are added by later migrations and later model modules.
"""

from __future__ import annotations

from pdpd.db.models.audit import AuditLog
from pdpd.db.models.binding import BindingAskCache, SourceFieldBinding
from pdpd.db.models.bulk import (
    BulkBucket,
    BulkBucketMember,
    BulkPageOutcome,
    BulkRun,
    SavedBulkAction,
)
from pdpd.db.models.catalog import CatalogDimensions, CssTemplate, FieldMapping, Pdp
from pdpd.db.models.connect import ConnectSession
from pdpd.db.models.contexts import StoreContext, StoreUserContext
from pdpd.db.models.editing import WipState
from pdpd.db.models.group_rules import (
    RelevanceReview,
    RelevanceVerdict,
    SourceGroupRule,
    StoreAddonSubscription,
)
from pdpd.db.models.identity import (
    Account,
    Store,
    StoreConnection,
    StoreUser,
    User,
)
from pdpd.db.models.jobs import Job
from pdpd.db.models.judge import JudgeReport
from pdpd.db.models.media import MediaItem
from pdpd.db.models.metrics import (
    MetricsBaseline,
    MetricsObservation,
    MetricsRollup,
    TrackedSku,
)
from pdpd.db.models.money import CreditLedgerEntry, CreditPurchase, SpendCap
from pdpd.db.models.notifications import Notification
from pdpd.db.models.session import Session
from pdpd.db.models.sources import ExternalSource
from pdpd.db.models.usage import EntityTriage, UsageEvent
from pdpd.db.models.version_tag import VersionTag
from pdpd.db.models.versions import PdpVersion
from pdpd.db.models.watch import SourcePdpLink, SourceWatch, WatchRun
from pdpd.db.models.webhooks import WebhookReceipt

__all__ = [
    "Account",
    "User",
    "Store",
    "StoreUser",
    "StoreConnection",
    "ConnectSession",
    "Pdp",
    "FieldMapping",
    "CssTemplate",
    "CatalogDimensions",
    "StoreContext",
    "StoreUserContext",
    "WipState",
    "PdpVersion",
    "VersionTag",
    "MediaItem",
    "MetricsObservation",
    "TrackedSku",
    "MetricsBaseline",
    "MetricsRollup",
    "SavedBulkAction",
    "BulkRun",
    "BulkBucket",
    "BulkBucketMember",
    "BulkPageOutcome",
    "JudgeReport",
    "Job",
    "AuditLog",
    "Session",
    "ExternalSource",
    "SourceFieldBinding",
    "BindingAskCache",
    "SourcePdpLink",
    "SourceWatch",
    "WatchRun",
    "SourceGroupRule",
    "RelevanceVerdict",
    "RelevanceReview",
    "StoreAddonSubscription",
    "Notification",
    "UsageEvent",
    "EntityTriage",
    "CreditLedgerEntry",
    "SpendCap",
    "CreditPurchase",
    "WebhookReceipt",
]
