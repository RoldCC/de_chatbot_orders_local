"""
order.py — Pydantic models for order creation and order responses.

OrderCreate: validated input payload when the LLM tool crear_orden is called.
Order: response shape returned to the caller after a successful order creation.
"""

from pydantic import BaseModel
from uuid import UUID
from decimal import Decimal
from datetime import datetime


class OrderCreate(BaseModel):
    """Input schema for creating a new order via the agent tool."""
    customer_id: UUID
    conversation_id: UUID | None = None   # Optional: may not exist if created outside chat
    material_id: UUID
    alto_cm: Decimal
    ancho_cm: Decimal
    largo_cm: Decimal
    cantidad: int = 1
    infill_pct: int                        # 1–100 — enforced by DB CHECK constraint
    acabado: str | None = None


class Order(BaseModel):
    """Response shape returned after order creation or lookup."""
    id: UUID
    reference: str                         # Human-readable: IMP-2026-0042
    status: str                            # pending | confirmed | printing | ready | delivered
    peso_gramos: Decimal | None = None     # Calculated at creation time
    precio_total: Decimal | None = None    # Calculated at creation time
    estimated_at: datetime | None = None   # Estimated delivery date
    created_at: datetime
