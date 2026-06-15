"""
customer.py — Pydantic model for a customer record.

Used for type-safe deserialization when reading customer rows from PostgreSQL.
Note: encrypted fields (_enc) are intentionally excluded — they are raw bytes
and should only be handled by services/privacy.py, not passed around as models.
"""

from pydantic import BaseModel
from uuid import UUID
from datetime import datetime


class Customer(BaseModel):
    id: UUID
    telegram_id_hash: str          # SHA-256 of the Telegram user ID (never the raw ID)
    consent: bool                  # True only after explicit client acceptance (Ley 8968)
    consent_at: datetime | None = None
    deleted_at: datetime | None = None   # Non-null = soft-deleted (right to erasure)
    created_at: datetime
