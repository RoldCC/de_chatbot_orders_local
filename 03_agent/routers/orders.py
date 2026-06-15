"""
routers/orders.py — REST API for order management.

These endpoints are consumed by the Streamlit admin panel (04_admin) to:
  - Retrieve an order by its human-readable reference.
  - List all orders, optionally filtered by status.
  - Advance an order's status (e.g. confirmed → printing).

All status changes go through update_order_status() in services/orders.py,
which guarantees an audit log entry is written atomically with every update.
"""

import os

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.requests import Request
from pydantic import BaseModel

from services import orders as orders_svc
from services.monitor import send_alert

router = APIRouter(prefix="/api/orders", tags=["orders"])

# Separate router for admin-protected order endpoints and client-facing /orders/{ref}.
admin_router = APIRouter(tags=["orders-admin"])
public_router = APIRouter(tags=["orders-public"])


async def _pool(request: Request):
    """FastAPI dependency: extract the asyncpg pool from app state."""
    return request.app.state.db


async def _require_admin(x_admin_secret: str = Header(...)):
    """Validate the shared admin secret. Returns 403 if missing or wrong."""
    if not x_admin_secret or x_admin_secret != os.environ.get("ADMIN_SECRET", ""):
        raise HTTPException(status_code=403, detail="Forbidden")


class StatusUpdate(BaseModel):
    """Request body for PATCH /api/orders/{order_id}/status and admin variant."""
    status: str
    nota: str | None = None


class WaitingNotification(BaseModel):
    """Request body for POST /admin/notifications/waiting."""
    material_id: str


@router.get("/{reference}")
async def get_order(reference: str, pool=Depends(_pool)):
    """Retrieve a single order by its human-readable reference (e.g. IMP-2026-0042)."""
    order = await orders_svc.get_order_by_reference(pool, reference)
    if not order:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return order


@router.get("/")
async def list_orders(status: str | None = None, pool=Depends(_pool)):
    """Return all orders, newest first. Pass ?status=pending to filter by status."""
    return await orders_svc.list_orders(pool, status_filter=status)


@router.patch("/{order_id}/status")
async def update_status(order_id: str, body: StatusUpdate, pool=Depends(_pool)):
    """Advance an order to a new status.

    Delegates to update_order_status() which writes both the status update
    and the audit log entry in a single atomic transaction.
    Actor is always 'admin' for calls through this endpoint.
    """
    try:
        await orders_svc.update_order_status(pool, order_id, body.status, "admin", body.nota)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"ok": True}


# ── Admin-protected order routes ──────────────────────────────────────────────

@admin_router.get("/admin/orders")
async def admin_list_orders(
    status: str | None = None,
    pool=Depends(_pool),
    _: None = Depends(_require_admin),
):
    """List all orders, optionally filtered by status. Requires X-Admin-Secret."""
    return await orders_svc.list_orders(pool, status_filter=status)


@admin_router.patch("/admin/orders/{order_id}/status")
async def admin_update_status(
    order_id: str,
    body: StatusUpdate,
    pool=Depends(_pool),
    _: None = Depends(_require_admin),
):
    """Advance an order's status. Atomically writes audit log. Requires X-Admin-Secret."""
    try:
        await orders_svc.update_order_status(pool, order_id, body.status, "admin", body.nota)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"ok": True}


@admin_router.post("/admin/notifications/waiting")
async def notify_waiting_clients(
    body: WaitingNotification,
    pool=Depends(_pool),
    _: None = Depends(_require_admin),
):
    """Alert the admin about orders on hold waiting for a material to be restocked.

    Note: raw client Telegram IDs are not stored (only SHA-256 hashes), so it is
    not possible to send direct Telegram messages to individual clients. This endpoint
    sends an admin-channel summary instead, listing order references (no PII).
    """
    rows = await pool.fetch(
        "SELECT o.reference, m.nombre, m.color"
        " FROM orders o JOIN materials m ON o.material_id = m.id"
        " WHERE o.material_id = $1 AND o.status = 'on_hold'",
        body.material_id,
    )
    if not rows:
        return {"ok": True, "waiting": 0, "orders": []}

    refs = [r["reference"] for r in rows]
    material_label = f"{rows[0]['nombre']} {rows[0]['color']}"
    send_alert(
        "stock",
        "EN_ESPERA",
        f"{material_label} — {len(refs)} órden(es): {', '.join(refs)}",
    )
    return {"ok": True, "waiting": len(refs), "orders": refs}


# ── Client-facing order route (no auth) ──────────────────────────────────────

@public_router.get("/orders/{reference}")
async def get_order_by_ref(reference: str, pool=Depends(_pool)):
    """Retrieve an order by its human-readable reference (e.g. IMP-2026-0042).
    Client-facing — no authentication required.
    """
    order = await orders_svc.get_order_by_reference(pool, reference)
    if not order:
        raise HTTPException(status_code=404, detail="Orden no encontrada")
    return order
