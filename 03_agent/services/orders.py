"""
orders.py — All stock operations and order lifecycle management.

This is the ONLY file allowed to read or modify materials.stock_unidades.
No stock logic exists in routers, agent, or admin layers.

ACID guarantee:
  Every order creation acquires a row-level lock on the material via
  SELECT FOR UPDATE inside an explicit transaction. This serializes concurrent
  requests for the same material: if 10 clients request the last 3 units
  simultaneously, the first 3 succeed and the remaining 7 receive
  InsufficientStockError — with no possibility of overselling.

Audit trail:
  Every orders.status change must insert a row in order_status_log.
  The update_order_status() function enforces this. Silent status updates
  are not permitted anywhere in the codebase.
"""

import os
from datetime import datetime, timedelta
import asyncpg

# Read from env at module load. Defaults to 5 if not set.
LOW_STOCK_THRESHOLD = int(os.environ.get("LOW_STOCK_THRESHOLD", "5"))


class InsufficientStockError(Exception):
    """Raised when a material has less stock than the requested quantity.

    The material_id is attached so callers can include it in notifications.
    """
    def __init__(self, material_id: str) -> None:
        self.material_id = material_id
        super().__init__(f"Stock insuficiente para material {material_id}")


async def create_order(
    pool: asyncpg.Pool,
    *,
    customer_id: str,
    conversation_id: str | None,
    material_id: str,
    alto_cm: float,
    ancho_cm: float,
    largo_cm: float,
    cantidad: int,
    infill_pct: int,
    acabado: str | None,
) -> dict:
    """Create an order atomically, decrementing stock under SELECT FOR UPDATE.

    Full sequence inside a single transaction:
      1. Lock the material row (FOR UPDATE blocks concurrent writers).
      2. Validate stock availability; raise InsufficientStockError if not enough.
      3. Calculate weight and price from dimensions, infill, and material price.
      4. Generate a unique human-readable reference (IMP-YYYY-NNNN).
      5. Decrement stock.
      6. Insert the order row.
      7. Insert the initial order_status_log entry ('pending').
      8. Insert a stock_alert if stock is now zero or below threshold.
      9. Return a summary dict to the LLM tool caller.

    All 9 steps commit together or roll back together on any failure.
    """
    async with pool.acquire() as conn:
        async with conn.transaction():

            # Step 1 — Lock the material row.
            # FOR UPDATE prevents any other transaction from reading or writing
            # this row until this transaction commits or rolls back. This is what
            # guarantees no two concurrent orders can oversell the same material.
            material = await conn.fetchrow(
                "SELECT * FROM materials WHERE id = $1 FOR UPDATE",
                material_id,
            )
            if material is None:
                raise ValueError(f"Material {material_id} no encontrado")

            # Step 2 — Validate stock.
            if material["stock_unidades"] < cantidad:
                raise InsufficientStockError(material_id)

            # Step 3 — Calculate weight and price.
            # Weight formula: bounding box volume × average filament density × infill ratio.
            # 1.24 g/cm³ is the average density across PLA, PETG, and ABS.
            # TPU is slightly denser (~1.21) but the difference is acceptable for estimates.
            # TODO: move density to a per-material DB column for better accuracy.
            volume_cm3 = alto_cm * ancho_cm * largo_cm
            peso_gramos = round(volume_cm3 * 1.24 * (infill_pct / 100) * cantidad, 2)
            precio_total = round(peso_gramos * float(material["precio_por_gramo"]), 2)

            # Step 4 — Generate reference.
            # Count existing orders this calendar year to produce a sequential suffix.
            # Padded to 4 digits: IMP-2026-0001, IMP-2026-0042, etc.
            year = datetime.utcnow().year
            count = await conn.fetchval(
                "SELECT COUNT(*) FROM orders WHERE created_at >= $1",
                datetime(year, 1, 1),
            )
            reference = f"IMP-{year}-{str(int(count) + 1).zfill(4)}"

            # Step 5 — Decrement stock.
            await conn.execute(
                "UPDATE materials SET stock_unidades = stock_unidades - $1, updated_at = NOW() WHERE id = $2",
                cantidad,
                material_id,
            )

            # Step 6 — Insert order.
            # estimated_at is a rough placeholder (3 calendar days from now).
            # A future improvement would compute this from the print queue length.
            order_id = await conn.fetchval(
                """
                INSERT INTO orders (
                    customer_id, conversation_id, material_id, reference,
                    alto_cm, ancho_cm, largo_cm, cantidad, infill_pct, acabado,
                    peso_gramos, precio_total, status, estimated_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,'pending',$13)
                RETURNING id
                """,
                customer_id, conversation_id, material_id, reference,
                alto_cm, ancho_cm, largo_cm, cantidad, infill_pct, acabado,
                peso_gramos, precio_total,
                datetime.utcnow() + timedelta(days=3),
            )

            # Step 7 — Audit log entry for the initial 'pending' status.
            # status_anterior is NULL because there is no prior state.
            await conn.execute(
                "INSERT INTO order_status_log (order_id, status_anterior, status_nuevo, cambiado_por)"
                " VALUES ($1, NULL, 'pending', 'agent')",
                order_id,
            )

            # Step 8 — Stock alert if stock is now zero or below threshold.
            new_stock = material["stock_unidades"] - cantidad
            if new_stock == 0:
                await conn.execute(
                    "INSERT INTO stock_alerts (material_id, stock_al_momento, tipo) VALUES ($1, 0, 'agotado')",
                    material_id,
                )
            elif new_stock < LOW_STOCK_THRESHOLD:
                await conn.execute(
                    "INSERT INTO stock_alerts (material_id, stock_al_momento, tipo) VALUES ($1, $2, 'bajo')",
                    material_id,
                    new_stock,
                )

            # Step 9 — Return summary to the LLM tool caller.
            return {
                "id": str(order_id),
                "reference": reference,
                "peso_gramos": peso_gramos,
                "precio_total": precio_total,
                "status": "pending",
                "estimated_days": 3,
                "material_agotado": new_stock == 0,   # Flag to trigger admin notification
            }


async def update_order_status(
    pool: asyncpg.Pool,
    order_id: str,
    new_status: str,
    actor: str,
    nota: str | None = None,
) -> None:
    """Update an order's status and append an audit log entry atomically.

    Both the UPDATE on orders and the INSERT into order_status_log happen inside
    the same transaction. If either fails, neither is committed — the audit trail
    is always consistent with the actual status.

    delivered_at is set automatically when status = 'delivered', eliminating
    the need for callers to pass a timestamp.
    """
    async with pool.acquire() as conn:
        async with conn.transaction():
            current = await conn.fetchval(
                "SELECT status FROM orders WHERE id = $1", order_id
            )
            if current is None:
                raise ValueError(f"Orden {order_id} no encontrada")

            await conn.execute(
                "UPDATE orders SET status = $1,"
                # CASE expression sets delivered_at only on the final transition,
                # preserving the value if the order is updated again later.
                " delivered_at = CASE WHEN $1 = 'delivered' THEN NOW() ELSE delivered_at END"
                " WHERE id = $2",
                new_status,
                order_id,
            )
            await conn.execute(
                "INSERT INTO order_status_log (order_id, status_anterior, status_nuevo, cambiado_por, nota)"
                " VALUES ($1, $2, $3, $4, $5)",
                order_id, current, new_status, actor, nota,
            )


async def get_order_by_reference(pool: asyncpg.Pool, reference: str) -> dict | None:
    """Look up an order by its human-readable reference (e.g. IMP-2026-0042).

    Joins with materials to include the material name and color in the result,
    which the LLM uses to describe the order to the client without needing
    a second query.
    """
    row = await pool.fetchrow(
        """
        SELECT o.id, o.reference, o.status, o.peso_gramos, o.precio_total,
               o.estimated_at, o.created_at, m.nombre AS material, m.color
        FROM orders o
        JOIN materials m ON o.material_id = m.id
        WHERE o.reference = $1
        """,
        reference,
    )
    return dict(row) if row else None


async def list_orders(pool: asyncpg.Pool, status_filter: str | None = None) -> list[dict]:
    """Return all orders, optionally filtered by status, newest first.

    Used by the Streamlit admin panel to populate the orders page.
    Joins with materials so each row includes material name and color
    without requiring the admin to do a secondary lookup.
    """
    if status_filter:
        rows = await pool.fetch(
            """
            SELECT o.id, o.reference, o.status, o.precio_total, o.created_at,
                   m.nombre AS material, m.color
            FROM orders o JOIN materials m ON o.material_id = m.id
            WHERE o.status = $1 ORDER BY o.created_at DESC
            """,
            status_filter,
        )
    else:
        rows = await pool.fetch(
            """
            SELECT o.id, o.reference, o.status, o.precio_total, o.created_at,
                   m.nombre AS material, m.color
            FROM orders o JOIN materials m ON o.material_id = m.id
            ORDER BY o.created_at DESC
            """
        )
    return [dict(r) for r in rows]
