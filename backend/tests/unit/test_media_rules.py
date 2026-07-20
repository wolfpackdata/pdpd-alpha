"""Unit: the media rules that need no database (spec 01 §5, issue #34).

Video-file detection (accept any file type *except* a video file), the two-door placement
prompt shape, and the draft-cap discard prompt's one-click default (the oldest draft).
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from pdpd.stores import media as media_service
from pdpd.stores.editing import DRAFT_CAP, DraftCapReached, DraftSummary

pytestmark = pytest.mark.unit


# --- video-file refusal ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "content_type,filename",
    [
        ("video/mp4", "clip.mp4"),
        ("video/quicktime", None),
        (None, "demo.MOV"),
        (None, "reel.webm"),
        ("VIDEO/MPEG", "x"),
    ],
)
def test_video_files_are_detected(content_type, filename):
    assert media_service.is_video(content_type=content_type, filename=filename) is True


@pytest.mark.parametrize(
    "content_type,filename",
    [
        ("image/png", "photo.png"),
        ("image/jpeg", "shot.JPG"),
        ("application/pdf", "spec.pdf"),
        (None, "diagram.svg"),
        ("text/plain", None),
        (None, None),
    ],
)
def test_non_video_files_are_accepted(content_type, filename):
    assert media_service.is_video(content_type=content_type, filename=filename) is False


# --- placement prompt shape ------------------------------------------------------------------
def test_placement_prompt_offers_the_two_doors():
    targets = {o["target"] for o in media_service.PLACEMENT_PROMPT["options"]}
    assert targets == {media_service.PLACE_ON_PDP, media_service.STORE_FOR_LATER}


# --- draft-cap discard prompt ----------------------------------------------------------------
def test_draft_cap_prompt_defaults_to_the_oldest_draft():
    base = dt.datetime(2026, 7, 1, tzinfo=dt.UTC)
    drafts = [
        DraftSummary(
            version_id=uuid.uuid4(), content_hash=f"h{i}", created_at=base + dt.timedelta(days=i)
        )
        for i in range(DRAFT_CAP)
    ]
    exc = DraftCapReached(drafts)
    assert exc.cap == DRAFT_CAP
    # Oldest-first ordering means the default discard is drafts[0] (the oldest).
    assert exc.default_discard_version_id == drafts[0].version_id
