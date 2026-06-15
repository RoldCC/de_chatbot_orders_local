"""
pages/clientes.py — Customer list with PII decryption and right-to-erasure.

All data comes from HTTP calls to the agent service (http://agent:8000).
No direct database access. No imports from 03_agent. The encryption key
lives exclusively in the agent container — admin calls the agent decrypt
endpoint and receives plaintext over the internal Docker network.

Default view: anonymized (UUID prefix only, no PII fields).
"Ver datos" button: calls GET /admin/customers/{id}/decrypt on the agent.
"Eliminar datos" button: calls DELETE /admin/customers/{id} on the agent,
  which performs the Ley 8968 right-to-erasure soft delete.
"""

import os

import httpx
import streamlit as st

AGENT_URL = os.environ.get("AGENT_URL", "http://agent:8000")
_HEADERS = {"X-Admin-Secret": os.environ.get("ADMIN_SECRET", "")}

# ── Page rendering ────────────────────────────────────────────────────────────
st.title("Clientes")

try:
    resp = httpx.get(f"{AGENT_URL}/admin/customers", headers=_HEADERS, timeout=10)
    resp.raise_for_status()
    customers = resp.json()
except httpx.HTTPError as exc:
    st.error(f"No se pudo conectar al agente: {exc}")
    st.stop()

if not customers:
    st.info("No hay clientes registrados.")
else:
    for c in customers:
        deleted = c["deleted_at"] is not None
        icon = "🗑️" if deleted else "👤"
        with st.expander(f"{icon} {c['id'][:8]}… — {c['created_at'][:10]}"):
            st.write(f"**Consentimiento:** {'✅' if c['consent'] else '❌'} {c.get('consent_at') or ''}")
            st.write(f"**Estado:** {'Eliminado' if deleted else 'Activo'}")

            if not deleted:
                col1, col2 = st.columns(2)

                with col1:
                    if c.get("has_pii") and st.button("Ver datos", key=f"dec_{c['id']}"):
                        try:
                            dr = httpx.get(
                                f"{AGENT_URL}/admin/customers/{c['id']}/decrypt",
                                headers=_HEADERS,
                                timeout=10,
                            )
                            dr.raise_for_status()
                            pii = dr.json()
                            st.write("**Nombre:**",    pii.get("nombre")    or "—")
                            st.write("**Email:**",     pii.get("email")     or "—")
                            st.write("**Teléfono:**",  pii.get("telefono")  or "—")
                            st.write("**Dirección:**", pii.get("direccion") or "—")
                        except httpx.HTTPError as exc:
                            st.error(f"No se pudo descifrar: {exc}")

                with col2:
                    if st.button("Eliminar datos (derecho al olvido)", key=f"del_{c['id']}"):
                        try:
                            dr = httpx.delete(
                                f"{AGENT_URL}/admin/customers/{c['id']}",
                                headers=_HEADERS,
                                timeout=10,
                            )
                            dr.raise_for_status()
                            st.success("Datos eliminados.")
                            st.rerun()
                        except httpx.HTTPError as exc:
                            st.error(f"Error al eliminar: {exc}")
