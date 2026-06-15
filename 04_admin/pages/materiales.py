"""
pages/materiales.py — Material catalog and stock management.

All data comes from HTTP calls to the agent service (http://agent:8000).
No direct database access. No imports from 03_agent.

Stock update flow:
  1. Admin sets new quantity and presses Guardar.
  2. PATCH /admin/materials/{id}/stock → agent updates DB + inserts stock_alert.
  3. This page sends the appropriate Telegram notification after a successful update.
"""

import os

import httpx
import streamlit as st

from notifications.telegram import notify_stock_agotado, notify_stock_bajo

AGENT_URL = os.environ.get("AGENT_URL", "http://agent:8000")
_HEADERS = {"X-Admin-Secret": os.environ.get("ADMIN_SECRET", "")}
LOW_STOCK_THRESHOLD = int(os.environ.get("LOW_STOCK_THRESHOLD", "5"))

# ── Page rendering ────────────────────────────────────────────────────────────
st.title("Materiales")

try:
    resp = httpx.get(f"{AGENT_URL}/materials", timeout=10)
    resp.raise_for_status()
    materials = resp.json()
except httpx.HTTPError as exc:
    st.error(f"No se pudo conectar al agente: {exc}")
    st.stop()

if not materials:
    st.warning("No hay materiales activos.")
else:
    for m in materials:
        stock = m["stock_unidades"]
        alert = "🚨" if stock == 0 else ("⚠️" if stock < LOW_STOCK_THRESHOLD else "✅")
        with st.expander(f"{alert} {m['nombre']} {m['color']} — Stock: {stock}"):
            st.write(f"**Precio/g:** ₡{float(m['precio_por_gramo']):.4f}")
            if m.get("descripcion"):
                st.write(m["descripcion"])

            new_stock = st.number_input(
                "Actualizar stock", min_value=0, value=stock, step=1, key=f"stock_{m['id']}"
            )
            if st.button("Guardar", key=f"save_{m['id']}"):
                try:
                    r = httpx.patch(
                        f"{AGENT_URL}/admin/materials/{m['id']}/stock",
                        headers=_HEADERS,
                        json={"stock": new_stock},
                        timeout=10,
                    )
                    r.raise_for_status()
                    # Telegram notification stays in the admin layer.
                    if new_stock == 0:
                        notify_stock_agotado(m["nombre"], m["color"])
                    elif new_stock < LOW_STOCK_THRESHOLD:
                        notify_stock_bajo(m["nombre"], m["color"], new_stock)
                    st.success("Stock actualizado.")
                    st.rerun()
                except httpx.HTTPError as exc:
                    st.error(f"Error al actualizar: {exc}")
