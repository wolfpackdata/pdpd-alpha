"""CSS ingestion + the direct-upload fallback over a real instance (spec 01 §2.3).

Covers the issue's CSS behaviors: the authenticated theme read stores a content-hashed bundle
in the blob seam; when the read is unavailable the editor **refuses a preview** until an upload
arrives; the upload fallback (source=upload) restores preview; and a re-read of an unchanged
theme upserts rather than duplicating.
"""

from __future__ import annotations

import pytest
from seed import seed_connected_store
from sqlalchemy import func, select

from pdpd.adapters.shopify.adapter import MockShopifyAdapter
from pdpd.adapters.shopify.fixtures.generate import build_fixture
from pdpd.adapters.shopify.transport import MockShopifyTransport
from pdpd.catalog import css as css_mod
from pdpd.db.models.catalog import CssTemplate
from pdpd.db.session import build_sessionmaker

pytestmark = pytest.mark.component


def _themeless_adapter() -> MockShopifyAdapter:
    """A mock whose store serves no theme CSS — forces the upload-fallback path."""
    store = build_fixture()
    store["themeStylesheets"] = []
    return MockShopifyAdapter(transport=MockShopifyTransport(store=store))


def _css_rows(engine, store_id) -> list[CssTemplate]:
    maker = build_sessionmaker(engine)
    with maker() as db:
        return list(db.scalars(select(CssTemplate).where(CssTemplate.store_id == store_id)).all())


def test_theme_read_stores_a_content_hashed_bundle(migrated_instance):
    engine = migrated_instance.engine
    blobs = migrated_instance.seams.blobs
    seeded = seed_connected_store(engine)

    maker = build_sessionmaker(engine)
    with maker() as db:
        result = css_mod.ingest_theme_css(db, seeded.store_id, MockShopifyAdapter(), blobs)
        db.commit()

    assert result.status == css_mod.INGESTED
    assert result.source == "api"
    # The bundle bytes live in the blob seam addressed by the returned content hash.
    assert blobs.exists(result.content_hash)

    rows = _css_rows(engine, seeded.store_id)
    assert len(rows) == 1
    assert rows[0].source == "api"
    assert rows[0].content_hash == result.content_hash
    assert rows[0].variant_signature == result.variant_signature

    # Preview is now possible.
    with maker() as db:
        assert css_mod.store_has_preview_css(db, seeded.store_id) is True
        css_mod.require_preview_css(db, seeded.store_id)  # does not raise


def test_upload_fallback_when_theme_read_fails(migrated_instance):
    engine = migrated_instance.engine
    blobs = migrated_instance.seams.blobs
    seeded = seed_connected_store(engine)

    maker = build_sessionmaker(engine)
    # The theme read is unavailable → upload_required, nothing written, preview refused.
    with maker() as db:
        result = css_mod.ingest_theme_css(db, seeded.store_id, _themeless_adapter(), blobs)
        db.commit()
    assert result.status == css_mod.UPLOAD_REQUIRED
    assert result.content_hash is None

    with maker() as db:
        assert css_mod.store_has_preview_css(db, seeded.store_id) is False
        with pytest.raises(css_mod.PreviewBlockedError):
            css_mod.require_preview_css(db, seeded.store_id)

    # The merchant uploads a stylesheet directly → preview restored, source=upload.
    with maker() as db:
        uploaded = css_mod.ingest_uploaded_css(
            db, seeded.store_id, blobs, [".product { color: #111; }"]
        )
        db.commit()
    assert uploaded.status == css_mod.INGESTED
    assert uploaded.source == "upload"
    assert blobs.exists(uploaded.content_hash)

    with maker() as db:
        css_mod.require_preview_css(db, seeded.store_id)  # no longer raises

    rows = _css_rows(engine, seeded.store_id)
    assert [r.source for r in rows] == ["upload"]


def test_empty_upload_is_refused(migrated_instance):
    engine = migrated_instance.engine
    blobs = migrated_instance.seams.blobs
    seeded = seed_connected_store(engine)
    maker = build_sessionmaker(engine)
    with maker() as db:
        with pytest.raises(ValueError):
            css_mod.ingest_uploaded_css(db, seeded.store_id, blobs, ["", "   "])


def test_reingesting_unchanged_theme_upserts(migrated_instance):
    engine = migrated_instance.engine
    blobs = migrated_instance.seams.blobs
    seeded = seed_connected_store(engine)
    maker = build_sessionmaker(engine)

    with maker() as db:
        css_mod.ingest_theme_css(db, seeded.store_id, MockShopifyAdapter(), blobs)
        db.commit()
    with maker() as db:
        css_mod.ingest_theme_css(db, seeded.store_id, MockShopifyAdapter(), blobs)
        db.commit()

    # Same theme, same variant signature → one row (upsert), not two.
    maker2 = build_sessionmaker(engine)
    with maker2() as db:
        count = db.scalar(
            select(func.count())
            .select_from(CssTemplate)
            .where(CssTemplate.store_id == seeded.store_id)
        )
    assert count == 1
