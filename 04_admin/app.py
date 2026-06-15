"""
app.py — Streamlit admin panel entry point.

This is the first file Streamlit loads when the admin service starts.
It has two responsibilities:
  1. Load environment variables from .env (so all pages inherit them).
  2. Enforce session-based password authentication before any content renders.

Authentication layers:
  - Layer 1 (nginx): HTTP Basic Auth via .htpasswd — blocks unauthenticated
    TCP connections before they reach Streamlit.
  - Layer 2 (this file): Password form stored in Streamlit session state —
    provides defense-in-depth in case nginx is bypassed (e.g. direct Docker
    network access during development).

Navigation is defined in the sidebar. Streamlit auto-discovers pages in the
pages/ subdirectory and makes them accessible by URL, but the auth check in
this file runs on every page load because Streamlit re-executes app.py on
each navigation event.
"""

import os
import streamlit as st
from dotenv import load_dotenv

# Load .env from the project root so all environment variables (DB credentials,
# encryption key, Telegram tokens) are available to pages and services.
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

st.set_page_config(page_title="Imprex Admin", page_icon="🖨️", layout="wide")

# Read the admin password once at startup.
# If not configured, the panel refuses to load — a misconfigured ADMIN_PASSWORD
# is treated as a configuration error, not a security hole.
_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")


def _check_auth() -> bool:
    """Return True if the session is authenticated, otherwise render the login form.

    Uses Streamlit session state to remember authentication across page
    navigations within the same browser session. Each new browser tab or
    session starts unauthenticated.
    """
    if not _ADMIN_PASSWORD:
        st.error("ADMIN_PASSWORD no configurada. Definila en .env antes de usar el panel.")
        return False

    # Already authenticated in this session — skip the form.
    if st.session_state.get("authenticated"):
        return True

    # Render the login form. st.form prevents partial submissions.
    with st.form("login"):
        st.subheader("Acceso al panel de administración")
        pwd = st.text_input("Contraseña", type="password")
        submitted = st.form_submit_button("Ingresar")
        if submitted:
            if pwd == _ADMIN_PASSWORD:
                st.session_state["authenticated"] = True
                st.rerun()   # Reload the page as authenticated
            else:
                st.error("Contraseña incorrecta.")
    return False


# Gate: if authentication fails, st.stop() halts all further rendering.
# Pages in the pages/ directory will not execute either.
if not _check_auth():
    st.stop()

# ── Navigation sidebar ────────────────────────────────────────────────────────
st.sidebar.title("Imprex Admin 🖨️")
st.sidebar.page_link("pages/ordenes.py",    label="Órdenes")
st.sidebar.page_link("pages/materiales.py", label="Materiales")
st.sidebar.page_link("pages/clientes.py",   label="Clientes")
st.sidebar.page_link("chat/agent_admin.py", label="Chat operaciones")

# Logout clears all session state, forcing re-authentication on the next action.
if st.sidebar.button("Cerrar sesión"):
    st.session_state.clear()
    st.rerun()

# ── Home screen ───────────────────────────────────────────────────────────────
st.title("Panel de administración")
st.info("Usá el menú lateral para navegar entre secciones.")
