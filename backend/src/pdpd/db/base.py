"""The SQLAlchemy 2 declarative base.

Zero models and zero migrations ship in this unit — the schema is the *next* milestone
unit. This base exists so Alembic has a ``target_metadata`` to autogenerate against and so
the storage code that follows has one place to hang models.
"""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for all pdpd ORM models (none defined yet)."""
