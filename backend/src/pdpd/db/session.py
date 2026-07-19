"""The ORM ``Session`` factory for one instance's engine.

The app holds a :class:`sessionmaker` bound to the instance's engine; the request-scoped
``get_db`` dependency (:mod:`pdpd.auth.dependencies`) opens one per request and closes it
after. Kept tiny and separate so the wiring has one home and no import cycles.
"""

from __future__ import annotations

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker


def build_sessionmaker(engine: Engine) -> sessionmaker[Session]:
    """A :class:`sessionmaker` bound to ``engine`` (autoflush on, no autocommit)."""
    return sessionmaker(bind=engine, autoflush=True, expire_on_commit=False)
