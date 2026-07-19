"""Account-layer endpoints (spec 06 §1/§2).

The account is the thin cross-store layer — its only job here is the **store switcher**: list
every store the current user holds a seat on, with that seat's role. This is the one
sanctioned cross-store read (spec 08 §3); everything else is store-scoped.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from pdpd.auth.dependencies import AuthContext, current_session, get_db
from pdpd.db.models.identity import Store, StoreUser

router = APIRouter(prefix="/account", tags=["account"])


class StoreListing(BaseModel):
    store_id: str
    name: str
    platform: str
    role: str


@router.get("/stores", response_model=list[StoreListing])
def list_stores(
    ctx: AuthContext = Depends(current_session),
    db: DbSession = Depends(get_db),
) -> list[StoreListing]:
    """The switcher: every store the caller has a seat on, with their role on it."""
    rows = db.execute(
        select(Store, StoreUser.role)
        .join(StoreUser, StoreUser.store_id == Store.id)
        .where(StoreUser.user_id == ctx.user.id)
        .order_by(Store.name)
    ).all()
    return [
        StoreListing(store_id=str(store.id), name=store.name, platform=store.platform, role=role)
        for store, role in rows
    ]
