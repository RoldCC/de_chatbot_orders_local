"""
tools.py — Tool definitions and dispatcher for the LLM agent.

This file has two responsibilities:
  1. TOOLS list: JSON schemas sent to the LLM so it knows which tools exist,
     what arguments they accept, and when to call them.
  2. dispatch(): receives a tool name + args from the LLM and executes the
     corresponding business logic by delegating to the services layer.

The dispatch function captures the db pool, customer context, and bot instance
via keyword arguments rather than global state, making it testable and
keeping dependencies explicit.
"""

import os
import asyncpg
from telegram import Bot

from services import materials as materials_svc
from services import orders as orders_svc

# ── Tool schemas ──────────────────────────────────────────────────────────────
# These are sent to the LLM on every API call. The LLM uses the 'description'
# fields to decide which tool to call and when. Keep descriptions precise —
# vague descriptions cause the LLM to call tools at the wrong time.
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "consultar_stock",
            "description": "Consulta los materiales disponibles y su stock actual en la base de datos.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calcular_precio",
            "description": "Calcula el precio de una pieza dado su material, dimensiones y porcentaje de relleno.",
            "parameters": {
                "type": "object",
                "properties": {
                    "material_id": {"type": "string", "description": "UUID del material"},
                    "alto_cm":     {"type": "number"},
                    "ancho_cm":    {"type": "number"},
                    "largo_cm":    {"type": "number"},
                    "cantidad":    {"type": "integer", "default": 1},
                    "infill_pct":  {"type": "integer", "description": "Porcentaje de relleno (1-100)"},
                },
                "required": ["material_id", "alto_cm", "ancho_cm", "largo_cm", "infill_pct"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "crear_orden",
            # The description explicitly states the pre-condition (client confirmed)
            # to prevent the LLM from creating orders without explicit client approval.
            "description": (
                "Crea una orden en la base de datos. "
                "Solo llamar cuando el cliente haya confirmado explícitamente la cotización."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "material_id": {"type": "string"},
                    "alto_cm":     {"type": "number"},
                    "ancho_cm":    {"type": "number"},
                    "largo_cm":    {"type": "number"},
                    "cantidad":    {"type": "integer", "default": 1},
                    "infill_pct":  {"type": "integer"},
                    "acabado":     {"type": "string"},
                },
                "required": ["material_id", "alto_cm", "ancho_cm", "largo_cm", "infill_pct"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_estado_orden",
            "description": "Consulta el estado actual de una orden por su número de referencia.",
            "parameters": {
                "type": "object",
                "properties": {
                    "referencia": {"type": "string", "description": "Ej: IMP-2026-0042"},
                },
                "required": ["referencia"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "escalar_a_admin",
            "description": "Notifica al administrador y pausa la respuesta automática.",
            "parameters": {
                "type": "object",
                "properties": {
                    "razon": {"type": "string"},
                },
                "required": ["razon"],
            },
        },
    },
]


async def dispatch(
    name: str,
    args: dict,
    *,
    pool: asyncpg.Pool,
    customer_id: str,
    conversation_id: str,
    bot: Bot,
) -> dict:
    """Execute a tool by name and return a result dict for the LLM.

    All results are serialized to JSON by the LLM loop (llm.py) and appended
    as 'tool' role messages. Keep result dicts flat and descriptive so the LLM
    can extract the information it needs without ambiguity.
    """

    # ── consultar_stock ───────────────────────────────────────────────────────
    # Returns all active materials with real-time stock levels.
    # The LLM uses this to recommend materials and filter out unavailable ones.
    if name == "consultar_stock":
        rows = await materials_svc.list_active_materials(pool)
        return {"materiales": rows}

    # ── calcular_precio ───────────────────────────────────────────────────────
    # Calculates the quotation from dimensions, infill, and material price.
    # Uses the same weight formula as create_order to ensure consistency:
    # peso = volume × 1.24 g/cm³ × (infill/100) × cantidad
    if name == "calcular_precio":
        material = await materials_svc.get_material(pool, args["material_id"])
        if material is None:
            return {"error": "Material no encontrado"}
        cantidad = args.get("cantidad", 1)
        volume = args["alto_cm"] * args["ancho_cm"] * args["largo_cm"]
        peso = round(volume * 1.24 * (args["infill_pct"] / 100) * cantidad, 2)
        precio = round(peso * float(material["precio_por_gramo"]), 2)
        return {
            "material": material["nombre"],
            "color": material["color"],
            "peso_gramos": peso,
            "precio_total": precio,
            "moneda": "CRC",
            "stock_disponible": material["stock_unidades"],
        }

    # ── crear_orden ───────────────────────────────────────────────────────────
    # Delegates to create_order() which runs the full ACID transaction.
    # On InsufficientStockError the admin is notified and an error is returned
    # to the LLM so it can inform the client and suggest alternatives.
    if name == "crear_orden":
        try:
            result = await orders_svc.create_order(
                pool,
                customer_id=customer_id,
                conversation_id=conversation_id,
                material_id=args["material_id"],
                alto_cm=args["alto_cm"],
                ancho_cm=args["ancho_cm"],
                largo_cm=args["largo_cm"],
                cantidad=args.get("cantidad", 1),
                infill_pct=args["infill_pct"],
                acabado=args.get("acabado"),
            )
            # Notify admin if the order exhausted the material's stock.
            if result["material_agotado"]:
                await _notify_admin(bot, f"⚠️ Material agotado tras orden {result['reference']}")
            return result
        except orders_svc.InsufficientStockError as e:
            await _notify_admin(bot, f"⚠️ Stock insuficiente solicitado: {e.material_id}")
            return {"error": "stock_insuficiente"}

    # ── consultar_estado_orden ────────────────────────────────────────────────
    # Look up order status by human-readable reference.
    # The LLM uses the returned status and estimated_at to inform the client.
    if name == "consultar_estado_orden":
        order = await orders_svc.get_order_by_reference(pool, args["referencia"])
        if order is None:
            return {"error": "Orden no encontrada"}
        return order

    # ── escalar_a_admin ───────────────────────────────────────────────────────
    # Sends a Telegram notification to the owner. The LLM calls this when the
    # client requests something outside the agent's defined scope.
    if name == "escalar_a_admin":
        msg = f"🔔 Escalamiento — conv: {conversation_id}\nMotivo: {args['razon']}"
        await _notify_admin(bot, msg)
        return {"escalado": True}

    return {"error": f"Herramienta desconocida: {name}"}


async def _notify_admin(bot: Bot, message: str) -> None:
    """Send a Telegram message to the owner's admin chat.

    Silently skips if TELEGRAM_ADMIN_CHAT_ID is not configured (e.g. in tests).
    """
    admin_chat = os.environ.get("TELEGRAM_ADMIN_CHAT_ID")
    if admin_chat:
        await bot.send_message(chat_id=admin_chat, text=message)
