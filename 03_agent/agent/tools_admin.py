"""
agent/tools_admin.py — Tool definitions and dispatcher for the admin chat agent.

Admin tools have different permissions than client tools:
  - Can update stock (clients cannot)
  - Can change any order status including cancellation
  - Cannot create orders (that belongs to the client flow)
  - No Telegram bot dependency — admin chat is HTTP-only

The dispatcher calls the same service layer (services/) as all other paths,
so ACID guarantees and audit log requirements are automatically enforced.
"""

import os
import asyncpg

from services import materials as materials_svc
from services import orders as orders_svc

LOW_STOCK_THRESHOLD = int(os.environ.get("LOW_STOCK_THRESHOLD", "5"))

# ── Tool schemas sent to the LLM ──────────────────────────────────────────────
ADMIN_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "consultar_materiales",
            "description": "Consulta todos los materiales activos con su stock actual. Llamar SIEMPRE antes de actualizar_stock para obtener el stock actual y el UUID del material.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_ordenes",
            "description": "Lista órdenes del sistema. Sin filtro devuelve todas; con filtro devuelve las del estado indicado.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["pending", "confirmed", "printing", "ready", "delivered", "cancelled", "on_hold"],
                        "description": "Estado a filtrar. Omitir para ver todas.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "buscar_orden",
            "description": "Busca una orden específica por su referencia (ej: IMP-2026-0042). Usar para obtener detalles antes de cambiar estado.",
            "parameters": {
                "type": "object",
                "properties": {
                    "referencia": {"type": "string", "description": "Referencia de la orden (IMP-YYYY-NNNN)"},
                },
                "required": ["referencia"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "actualizar_stock",
            "description": "Actualiza el stock de un material. SOLO llamar después de confirmación explícita del dueño. Usar el UUID obtenido de consultar_materiales.",
            "parameters": {
                "type": "object",
                "properties": {
                    "material_id": {"type": "string", "description": "UUID del material"},
                    "nuevo_stock": {"type": "integer", "description": "Nueva cantidad de stock (unidades)"},
                },
                "required": ["material_id", "nuevo_stock"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cambiar_estado_orden",
            "description": "Cambia el estado de una orden y registra la entrada en el log de auditoría automáticamente. Para cancelaciones, llamar SOLO después de confirmación explícita.",
            "parameters": {
                "type": "object",
                "properties": {
                    "referencia": {"type": "string", "description": "Referencia de la orden (IMP-YYYY-NNNN)"},
                    "nuevo_estado": {
                        "type": "string",
                        "enum": ["confirmed", "printing", "ready", "delivered", "cancelled", "on_hold"],
                    },
                    "nota": {"type": "string", "description": "Nota para el log de auditoría (requerida para cancelaciones)"},
                },
                "required": ["referencia", "nuevo_estado"],
            },
        },
    },
]


async def dispatch(name: str, args: dict, *, pool: asyncpg.Pool) -> dict:
    """Execute an admin tool by name and return a result dict for the LLM.

    All results are serialized to JSON by the chat loop and appended as 'tool'
    role messages. Keep result dicts flat so the LLM can extract values easily.
    """

    if name == "consultar_materiales":
        rows = await materials_svc.list_active_materials(pool)
        # Flag low-stock items so the LLM can surface them without extra math.
        for r in rows:
            r["alerta"] = "agotado" if r["stock_unidades"] == 0 else (
                "bajo" if r["stock_unidades"] < LOW_STOCK_THRESHOLD else "ok"
            )
        return {"materiales": rows}

    if name == "consultar_ordenes":
        rows = await orders_svc.list_orders(pool, status_filter=args.get("status"))
        return {"ordenes": rows, "total": len(rows)}

    if name == "buscar_orden":
        order = await orders_svc.get_order_by_reference(pool, args["referencia"])
        if order is None:
            return {"error": f"Orden {args['referencia']} no encontrada"}
        return order

    if name == "actualizar_stock":
        new_stock = args["nuevo_stock"]
        material_id = args["material_id"]
        await pool.execute(
            "UPDATE materials SET stock_unidades = $1, updated_at = NOW() WHERE id = $2",
            new_stock, material_id,
        )
        if new_stock < LOW_STOCK_THRESHOLD:
            tipo = "agotado" if new_stock == 0 else "bajo"
            await pool.execute(
                "INSERT INTO stock_alerts (material_id, stock_al_momento, tipo) VALUES ($1, $2, $3)",
                material_id, new_stock, tipo,
            )
        return {"ok": True, "nuevo_stock": new_stock}

    if name == "cambiar_estado_orden":
        order = await orders_svc.get_order_by_reference(pool, args["referencia"])
        if order is None:
            return {"error": f"Orden {args['referencia']} no encontrada"}
        try:
            await orders_svc.update_order_status(
                pool,
                str(order["id"]),
                args["nuevo_estado"],
                "admin",
                args.get("nota"),
            )
        except ValueError as exc:
            return {"error": str(exc)}
        return {"ok": True, "referencia": args["referencia"], "estado": args["nuevo_estado"]}

    return {"error": f"Herramienta desconocida: {name}"}
