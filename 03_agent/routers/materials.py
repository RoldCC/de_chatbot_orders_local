"""
routers/materials.py — REST API for the materials catalog.

Public endpoints (no auth):
  GET /materials        — list all active materials with stock levels
  GET /materials/{id}   — single material by UUID

Admin endpoint (X-Admin-Secret header required):
  PATCH /admin/materials/{id}/stock — update stock quantity, record alert,
                                       send Telegram notification if below threshold.

Stock writes go through asyncpg directly here (not through services/orders.py)
because this is an admin restock operation, not a client order transaction.
SELECT FOR UPDATE is not needed — restocking is single-writer from the admin panel.
"""

import os

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.requests import Request
from pydantic import BaseModel

from services import materials as materials_svc
from services.monitor import send_alert

LOW_STOCK_THRESHOLD = int(os.environ.get("LOW_STOCK_THRESHOLD", "5"))

router = APIRouter(tags=["materials"])


async def _pool(request: Request):
    return request.app.state.db


async def _require_admin(x_admin_secret: str = Header(...)):
    """Validate the shared admin secret. Returns 403 if missing or wrong."""
    if not x_admin_secret or x_admin_secret != os.environ.get("ADMIN_SECRET", ""):
        raise HTTPException(status_code=403, detail="Forbidden")


class StockUpdate(BaseModel):
    stock: int


@router.get("/materials")
async def list_materials(pool=Depends(_pool)):
    """Return all active materials ordered by name and color."""
    return await materials_svc.list_active_materials(pool)


@router.get("/materials/{material_id}")
async def get_material(material_id: str, pool=Depends(_pool)):
    """Return a single active material by UUID."""
    m = await materials_svc.get_material(pool, material_id)
    if not m:
        raise HTTPException(status_code=404, detail="Material no encontrado")
    return m


@router.patch("/admin/materials/{material_id}/stock")
async def update_stock(
    material_id: str,
    body: StockUpdate,
    pool=Depends(_pool),
    _: None = Depends(_require_admin),
):
    """Update the stock for a material (admin restock operation).

    Inserts a stock_alert row when new stock hits zero or falls below threshold.
    Sends a Telegram alert via monitor.send_alert() on low/zero stock.
    Does NOT use SELECT FOR UPDATE — restock is single-writer; no race condition.
    """
    row = await pool.fetchrow(
        "SELECT nombre, color FROM materials WHERE id = $1 AND activo = TRUE",
        material_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Material no encontrado")

    await pool.execute(
        "UPDATE materials SET stock_unidades = $1, updated_at = NOW() WHERE id = $2",
        body.stock,
        material_id,
    )

    # Record and notify if stock is below threshold.
    if body.stock < LOW_STOCK_THRESHOLD:
        tipo = "agotado" if body.stock == 0 else "bajo"
        await pool.execute(
            "INSERT INTO stock_alerts (material_id, stock_al_momento, tipo) VALUES ($1, $2, $3)",
            material_id,
            body.stock,
            tipo,
        )
        # send_alert is the Telegram notification function from services/monitor.py.
        # Using it here because it is the only existing Telegram sender in the agent layer.
        send_alert("stock", tipo.upper(), f"{row['nombre']} {row['color']} stock={body.stock}")

    return {"ok": True, "stock": body.stock}
