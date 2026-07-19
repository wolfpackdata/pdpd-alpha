"""Session lifecycle against real Postgres: create, roll, expire, revoke (spec 06 §1)."""

from __future__ import annotations

import datetime as dt

import pytest

from pdpd.auth.config import AuthConfig
from pdpd.auth.sessions import (
    create_session,
    hash_token,
    load_valid_session,
    revoke_session,
)
from pdpd.db.models.identity import Account, User
from pdpd.db.models.session import Session as SessionRow

pytestmark = pytest.mark.component

CONFIG = AuthConfig(session_lifetime_days=30)


def _make_user(db, email="u@example.com"):
    account = Account()
    db.add(account)
    db.flush()
    user = User(account_id=account.id, email=email, password_hash="x")
    db.add(user)
    db.flush()
    return user


def test_create_stores_only_the_hash_not_the_token(db_session):
    user = _make_user(db_session)
    issued = create_session(db_session, user_id=user.id, auth_config=CONFIG)
    db_session.commit()
    assert issued.row.token_hash == hash_token(issued.token)
    assert issued.token not in issued.row.token_hash  # the raw token never lands in the row


def test_load_valid_rolls_the_expiry_window_forward(db_session):
    user = _make_user(db_session, "roll@example.com")
    issued = create_session(db_session, user_id=user.id, auth_config=CONFIG)
    # backdate the horizon so a roll is observable
    issued.row.expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)
    db_session.flush()
    before = issued.row.expires_at

    loaded = load_valid_session(db_session, issued.token, auth_config=CONFIG)
    assert loaded is not None
    assert loaded.expires_at > before  # slid forward to ~now + 30d


def test_expired_session_is_rejected(db_session):
    user = _make_user(db_session, "exp@example.com")
    issued = create_session(db_session, user_id=user.id, auth_config=CONFIG)
    issued.row.expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    db_session.flush()
    assert load_valid_session(db_session, issued.token, auth_config=CONFIG) is None


def test_revoked_session_is_rejected(db_session):
    user = _make_user(db_session, "rev@example.com")
    issued = create_session(db_session, user_id=user.id, auth_config=CONFIG)
    revoke_session(db_session, issued.row)
    assert load_valid_session(db_session, issued.token, auth_config=CONFIG) is None


def test_unknown_token_returns_none(db_session):
    assert load_valid_session(db_session, "no-such-token", auth_config=CONFIG) is None


def test_created_horizon_is_about_thirty_days(db_session):
    user = _make_user(db_session, "horizon@example.com")
    issued = create_session(db_session, user_id=user.id, auth_config=CONFIG)
    delta = issued.row.expires_at - dt.datetime.now(dt.UTC)
    assert dt.timedelta(days=29) < delta <= dt.timedelta(days=30)


def test_row_persists_and_reloads(db_session):
    user = _make_user(db_session, "persist@example.com")
    issued = create_session(db_session, user_id=user.id, auth_config=CONFIG)
    db_session.commit()
    fetched = db_session.get(SessionRow, issued.row.id)
    assert fetched is not None
    assert fetched.user_id == user.id
