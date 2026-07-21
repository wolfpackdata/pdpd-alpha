"""Store-scoped team endpoints (spec 06 §2, spec 08 §6).

The team surface is admin-only (seats/roles). It is where store-scoped authorization is
exercised end to end: :func:`require_admin` (membership + role) gates reads, and the
role-change route additionally requires the CSRF token — the mutating-route guard. Seat
counting per store (the seat-band number) is surfaced on the roster.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import (
    count_seats,
    get_db,
    require_admin,
    require_csrf,
)
from pdpd.db.models.identity import STORE_USER_ROLE, StoreUser, User

router = APIRouter(prefix="/stores", tags=["stores"])

_VALID_ROLES = set(STORE_USER_ROLE.enums)


class Seat(BaseModel):
    user_id: str
    email: str
    role: str
    metrics_visibility: bool


class TeamView(BaseModel):
    store_id: str
    seat_count: int
    seats: list[Seat]


class RoleChange(BaseModel):
    role: str


class MetricsVisibilityChange(BaseModel):
    metrics_visibility: bool


@router.get("/{store_id}/team", response_model=TeamView)
def get_team(
    store_id: uuid.UUID,
    _admin: StoreUser = Depends(require_admin),
    db: DbSession = Depends(get_db),
) -> TeamView:
    """The store's seat roster and seat count. Admin-only."""
    rows = db.execute(
        select(StoreUser, User.email)
        .join(User, User.id == StoreUser.user_id)
        .where(StoreUser.store_id == store_id)
        .order_by(User.email)
    ).all()
    seats = [
        Seat(
            user_id=str(su.user_id),
            email=email,
            role=su.role,
            metrics_visibility=su.metrics_visibility,
        )
        for su, email in rows
    ]
    return TeamView(store_id=str(store_id), seat_count=count_seats(db, store_id), seats=seats)


@router.post("/{store_id}/team/{user_id}/role", response_model=Seat)
def set_role(
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: RoleChange,
    _admin: StoreUser = Depends(require_admin),
    _csrf=Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> Seat:
    """Change a member's role on this store. Admin-only, CSRF-protected."""
    if payload.role not in _VALID_ROLES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"role must be one of {sorted(_VALID_ROLES)}",
        )
    seat = db.scalar(
        select(StoreUser).where(StoreUser.store_id == store_id, StoreUser.user_id == user_id)
    )
    if seat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such seat")
    seat.role = payload.role
    db.flush()
    email = db.scalar(select(User.email).where(User.id == user_id))
    return Seat(
        user_id=str(seat.user_id),
        email=email,
        role=seat.role,
        metrics_visibility=seat.metrics_visibility,
    )


@router.post("/{store_id}/team/{user_id}/metrics-visibility", response_model=Seat)
def set_metrics_visibility(
    store_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: MetricsVisibilityChange,
    _admin: StoreUser = Depends(require_admin),
    _csrf=Depends(require_csrf),
    db: DbSession = Depends(get_db),
) -> Seat:
    """Grant or revoke a member's metrics/ROI access (R7 Q25, spec 08 §6). Admin-only, CSRF-gated.

    Metrics are admin-by-default; this is how an admin opens the surface to a ``regular`` member (or
    closes it again). It writes the seat's ``metrics_visibility`` flag that
    :func:`pdpd.auth.dependencies.require_metrics_visibility` enforces server-side — so the grant is
    a real permission, not a UI toggle. Setting it on an admin's seat is a harmless no-op (an admin
    already sees metrics by role).
    """
    seat = db.scalar(
        select(StoreUser).where(StoreUser.store_id == store_id, StoreUser.user_id == user_id)
    )
    if seat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no such seat")
    seat.metrics_visibility = payload.metrics_visibility
    db.flush()
    email = db.scalar(select(User.email).where(User.id == user_id))
    return Seat(
        user_id=str(seat.user_id),
        email=email,
        role=seat.role,
        metrics_visibility=seat.metrics_visibility,
    )
