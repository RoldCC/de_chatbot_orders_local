"""
material.py — Pydantic model for a material catalog entry.

Represents a single material + color + finish combination.
Each row in the materials table is a unique SKU (e.g. PLA Blanco liso).
"""

from pydantic import BaseModel
from uuid import UUID
from decimal import Decimal


class Material(BaseModel):
    id: UUID
    nombre: str                      # Material type: PLA, PETG, ABS, TPU
    color: str                       # Color name: Blanco, Negro, Rojo, etc.
    acabado: str | None = None       # Finish type: liso, texturizado, etc.
    stock_unidades: int              # Current stock (informational — not locked)
    precio_por_gramo: Decimal        # Price per gram in CRC
    descripcion: str | None = None
    activo: bool                     # False = hidden from clients but data retained
