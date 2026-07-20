"""Inbound platform webhook endpoint (spec 06 §4, spec 01 §2).

The receiving door for catalog-change webhooks. It is **not** session/CSRF-authenticated — a
platform's webhook has no pdpd session; the delivery's **HMAC signature is the authentication**,
verified at the adapter seam. On a verified delivery the identifier index refresh is enqueued
(idempotent, replay-safe); a bad signature is 401 and a replay is an idempotent 200.

Until go-live the mock adapter is the platform, so the signature is the mock's shared secret and
the header names follow Shopify's (``X-Shopify-Hmac-SHA256`` / ``X-Shopify-Webhook-Id``).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session as DbSession

from pdpd.adapters.errors import WebhookVerificationError
from pdpd.adapters.registry import UnsupportedPlatformError, build_adapter
from pdpd.auth.dependencies import get_db
from pdpd.db.models.identity import Store
from pdpd.webhooks.receipt import receive_webhook

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

SHOPIFY_HMAC_HEADER = "X-Shopify-Hmac-SHA256"
SHOPIFY_DELIVERY_HEADER = "X-Shopify-Webhook-Id"


@router.post("/{platform}/{store_id}")
async def receive(
    platform: str,
    store_id: uuid.UUID,
    request: Request,
    db: DbSession = Depends(get_db),
) -> Response:
    """Receive one catalog-change delivery: verify → dedupe → enqueue a refresh.

    * bad signature → **401**; nothing stored.
    * replay of a seen delivery → **200** (idempotent no-op).
    * first verified delivery → **202** with the enqueued refresh job id.
    """
    store = db.get(Store, store_id)
    if store is None or store.platform != platform:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown store")

    try:
        adapter = build_adapter(platform)
    except UnsupportedPlatformError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    body = await request.body()
    signature = request.headers.get(SHOPIFY_HMAC_HEADER, "")
    delivery_id = request.headers.get(SHOPIFY_DELIVERY_HEADER)

    try:
        result = receive_webhook(
            db,
            store=store,
            adapter=adapter,
            payload=body,
            signature=signature,
            delivery_id=delivery_id,
        )
    except WebhookVerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid webhook signature"
        ) from exc

    if result.status == "duplicate":
        return Response(status_code=status.HTTP_200_OK)

    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content={
            "status": "accepted",
            "job_id": str(result.job.id) if result.job else None,
            "topic": result.event.topic.value if result.event else None,
        },
    )
