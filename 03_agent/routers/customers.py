"""
routers/customers.py — Admin REST API for customer management.

All endpoints require X-Admin-Secret header.

Why decryption lives here and not in admin:
  The admin container does not receive ENCRYPTION_KEY — it only knows ADMIN_SECRET.
  By routing decrypt requests through this endpoint, the key stays exclusively in
  the agent container. Admin gets back plaintext; it never touches ciphertext.

Endpoints:
  GET  /admin/customers              — list all customers (PII hidden by default)
  GET  /admin/customers/{id}/decrypt — return decrypted PII for one customer
  DELETE /admin/customers/{id}       — soft delete (right to erasure, Ley 8968)
"""

import os

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.requests import Request

from services import privacy

router = APIRouter(prefix="/admin/customers", tags=["customers"])


async def _pool(request: Request):
    return request.app.state.db


async def _require_admin(x_admin_secret: str = Header(...)):
    if not x_admin_secret or x_admin_secret != os.environ.get("ADMIN_SECRET", ""):
        raise HTTPException(status_code=403, detail="Forbidden")


@router.get("")
async def list_customers(pool=Depends(_pool), _: None = Depends(_require_admin)):
    """Return one row per customer (is_current = TRUE only).

    SCD2 means multiple rows can exist per customer. The list shows only the
    active version — historical rows are reachable via the id of old orders/conversations.

    has_pii: True when the current version has at least one _enc field populated.
    """
    rows = await pool.fetch(
        "SELECT id, consent, consent_at, deleted_at, created_at,"
        " (nombre_enc IS NOT NULL) AS has_pii"
        " FROM customers WHERE is_current = TRUE ORDER BY created_at DESC"
    )
    return [
        {
            "id": str(r["id"]),
            "consent": r["consent"],
            "consent_at": r["consent_at"].isoformat() if r["consent_at"] else None,
            "deleted_at": r["deleted_at"].isoformat() if r["deleted_at"] else None,
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "has_pii": bool(r["has_pii"]),
        }
        for r in rows
    ]


@router.get("/{customer_id}/decrypt")
async def decrypt_customer_pii(
    customer_id: str,
    pool=Depends(_pool),
    _: None = Depends(_require_admin),
):
    """Decrypt and return PII for one customer. ENCRYPTION_KEY stays in this container.

    Returns None for any field that is empty or whose ciphertext is invalid
    (e.g. a field set to the erasure placeholder). Never raises on bad ciphertext —
    returns None instead, so a partially-populated customer still shows other fields.
    """
    row = await pool.fetchrow(
        "SELECT nombre_enc, email_enc, telefono_enc, direccion_enc, deleted_at"
        " FROM customers WHERE id = $1",
        customer_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    if row["deleted_at"] is not None:
        raise HTTPException(status_code=410, detail="Datos eliminados")

    def _safe_decrypt(field) -> str | None:
        if not field:
            return None
        try:
            return privacy.decrypt(bytes(field))
        except Exception:
            # InvalidTag: ciphertext tampered with or erasure placeholder.
            return None

    return {
        "nombre":    _safe_decrypt(row["nombre_enc"]),
        "email":     _safe_decrypt(row["email_enc"]),
        "telefono":  _safe_decrypt(row["telefono_enc"]),
        "direccion": _safe_decrypt(row["direccion_enc"]),
    }


@router.delete("/{customer_id}")
async def soft_delete_customer(
    customer_id: str,
    pool=Depends(_pool),
    _: None = Depends(_require_admin),
):
    """Erase a customer's personal data across ALL SCD2 version rows (Ley 8968 Article 9).

    SCD2 means one customer may have multiple rows (different versions). The right
    to erasure must anonymize every version, not only the current one. We look up
    the telegram_id_hash from the supplied id and wipe every row sharing that hash.

    Rows are retained (deleted_at set, _enc overwritten) so linked orders remain
    valid for accounting. Hard deletes are never performed.
    """
    placeholder = b"\x00" * 12
    result = await pool.execute(
        "UPDATE customers"
        " SET deleted_at = NOW(),"
        "     nombre_enc = $2, email_enc = $2, telefono_enc = $2, direccion_enc = $2"
        " WHERE telegram_id_hash = (SELECT telegram_id_hash FROM customers WHERE id = $1)"
        "   AND deleted_at IS NULL",
        customer_id,
        placeholder,
    )
    if result == "UPDATE 0":
        raise HTTPException(status_code=404, detail="Cliente no encontrado o ya eliminado")
    return {"ok": True}
