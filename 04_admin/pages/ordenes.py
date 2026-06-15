"""
pages/ordenes.py — Order management page.

All data comes from HTTP calls to the agent service (http://agent:8000).
No direct database access. No imports from 03_agent.
The encryption key lives exclusively in the agent container — never here.

Status advancement: pending → confirmed → printing → ready → delivered.
Every PATCH call writes an audit log entry atomically inside the agent.
"""

import os

import httpx
import streamlit as st

from notifications.telegram import notify_delivered

AGENT_URL = os.environ.get("AGENT_URL", "http://agent:8000")
_HEADERS = {"X-Admin-Secret": os.environ.get("ADMIN_SECRET", "")}

_STATUS_FLOW = {
    "pending":   "confirmed",
    "confirmed": "printing",
    "printing":  "ready",
    "ready":     "delivered",
}

_STATUS_LABELS = {
    "pending":   "⏳ Pendiente",
    "confirmed": "✅ Confirmada",
    "printing":  "🖨️ Imprimiendo",
    "ready":     "📦 Lista",
    "delivered": "🏠 Entregada",
    "cancelled": "❌ Cancelada",
    "on_hold":   "⏸️ En espera",
}

# ── Page rendering ────────────────────────────────────────────────────────────
st.title("Órdenes")

status_opts = ["Todas", "pending", "confirmed", "printing", "ready", "delivered", "cancelled", "on_hold"]
selected = st.selectbox("Filtrar por estado", status_opts)
status_filter = None if selected == "Todas" else selected

params = {"status": status_filter} if status_filter else {}
try:
    resp = httpx.get(f"{AGENT_URL}/admin/orders", headers=_HEADERS, params=params, timeout=10)
    resp.raise_for_status()
    orders = resp.json()
except httpx.HTTPError as exc:
    st.error(f"No se pudo conectar al agente: {exc}")
    st.stop()

if not orders:
    st.info("No hay órdenes para mostrar.")
else:
    for o in orders:
        label = _STATUS_LABELS.get(o["status"], o["status"])
        with st.expander(f"{o['reference']} — {label} — ₡{o['precio_total']:,.0f}"):
            st.write(f"**Material:** {o['material']} {o['color']}")
            st.write(f"**Creada:** {o['created_at']}")

            next_status = _STATUS_FLOW.get(o["status"])
            if next_status:
                nota = st.text_input("Nota (opcional)", key=f"nota_{o['id']}")
                if st.button(f"Avanzar a '{next_status}'", key=f"btn_{o['id']}"):
                    try:
                        r = httpx.patch(
                            f"{AGENT_URL}/admin/orders/{o['id']}/status",
                            headers=_HEADERS,
                            json={"status": next_status, "nota": nota or None},
                            timeout=10,
                        )
                        r.raise_for_status()
                        if next_status == "delivered":
                            notify_delivered(o["reference"])
                        st.success(f"Estado actualizado a {next_status}")
                        st.rerun()
                    except httpx.HTTPError as exc:
                        st.error(f"Error al actualizar: {exc}")
