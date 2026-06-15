"""
materials.py — Read-only queries for the materials catalog.

These functions are called by the agent's tool dispatcher (agent/tools.py)
to answer client questions about available materials and stock levels.

Note: stock_unidades returned here is for informational purposes only.
Any operation that acts on stock (e.g. creating an order) must use
SELECT FOR UPDATE inside a transaction (see services/orders.py).
"""

import asyncpg


async def list_active_materials(pool: asyncpg.Pool) -> list[dict]:
    """Return all active materials ordered by name and color.

    Called by the consultar_stock tool to give the LLM a real-time view of
    what's available. The LLM uses this to recommend materials and inform
    the client of current stock before committing to a quotation.
    """
    rows = await pool.fetch(
        "SELECT id, nombre, color, acabado, stock_unidades, precio_por_gramo, descripcion "
        "FROM materials WHERE activo = TRUE ORDER BY nombre, color"
    )
    return [dict(r) for r in rows]


async def get_material(pool: asyncpg.Pool, material_id: str) -> dict | None:
    """Return a single active material by UUID, or None if not found / inactive.

    Called by the calcular_precio tool to retrieve the price per gram needed
    for the quotation calculation.
    """
    row = await pool.fetchrow(
        "SELECT id, nombre, color, acabado, stock_unidades, precio_por_gramo, descripcion "
        "FROM materials WHERE id = $1 AND activo = TRUE",
        material_id,
    )
    return dict(row) if row else None
