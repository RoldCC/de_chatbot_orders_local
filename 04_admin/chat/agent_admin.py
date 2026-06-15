"""
chat/agent_admin.py — Admin conversational operations assistant UI.

Calls POST agent:8000/admin/chat with the full conversation history on every
message. The system prompt is prepended here (client-side) so it stays in the
admin layer alongside the tool behavior description it documents.

Session state holds the display history (user + assistant turns only).
The system message is injected per-request but never shown in the UI.
"""

import os

import httpx
import streamlit as st

from chat.prompts_admin import ADMIN_SYSTEM_PROMPT

AGENT_URL = os.environ.get("AGENT_URL", "http://agent:8000")
_HEADERS = {"X-Admin-Secret": os.environ.get("ADMIN_SECRET", "")}

st.title("Chat de operaciones")
st.caption("Gestioná stock, órdenes y operaciones por mensaje de texto.")

if "admin_messages" not in st.session_state:
    st.session_state.admin_messages = []   # user/assistant turns only (no system)

# Render existing conversation
for msg in st.session_state.admin_messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if st.button("Limpiar conversación", key="clear"):
    st.session_state.admin_messages = []
    st.rerun()

# New message input
if prompt := st.chat_input("Escribí tu mensaje..."):
    st.session_state.admin_messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Procesando..."):
            # Prepend system message before sending — the agent endpoint is stateless.
            payload = [{"role": "system", "content": ADMIN_SYSTEM_PROMPT}] + st.session_state.admin_messages
            try:
                resp = httpx.post(
                    f"{AGENT_URL}/admin/chat",
                    headers=_HEADERS,
                    json={"messages": payload},
                    timeout=60,
                )
                resp.raise_for_status()
                reply = resp.json()["reply"]
            except httpx.HTTPError as exc:
                reply = f"⚠️ Error al conectar con el agente: {exc}"

        st.markdown(reply)

    st.session_state.admin_messages.append({"role": "assistant", "content": reply})
