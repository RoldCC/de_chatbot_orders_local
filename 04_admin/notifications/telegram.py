"""
notifications/telegram.py — All Telegram notifications sent to the business owner.

This is the single source of truth for every message the system sends to the
owner's Telegram chat. Centralizing them here means:
  - Message templates are updated in one place.
  - It is easy to audit what events trigger owner notifications.
  - Adding a new notification type does not require touching other files.

Implementation notes:
  - Uses synchronous httpx.post because Streamlit pages are not async and
    running asyncio.run() inside a Streamlit callback is unreliable.
  - The _send() helper silently swallows network errors so a failed
    notification never crashes the admin panel or the agent.
  - PII is never included in notification messages: only order references
    and UUIDs are sent, never client names or contact details.
"""

import os
import httpx

# Telegram Bot API endpoint for sending messages.
_BASE = "https://api.telegram.org/bot{token}/sendMessage"


def _send(text: str) -> None:
    """Send a message to the admin Telegram chat.

    Skips silently if TELEGRAM_BOT_TOKEN or TELEGRAM_ADMIN_CHAT_ID are not
    configured (e.g. during local development without a real bot token).
    Swallows all network exceptions so a notification failure never propagates
    to the caller.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "")
    if not token or not chat_id:
        return
    url = _BASE.format(token=token)
    try:
        httpx.post(url, json={"chat_id": chat_id, "text": text}, timeout=5)
    except Exception:
        pass  # Notification failure must never crash the caller


def notify_new_order(reference: str, material: str, color: str, precio: float) -> None:
    """Notify the owner when a new order is confirmed by the agent."""
    _send(
        f"🆕 Nueva orden confirmada\n"
        f"Ref: {reference}\n"
        f"Material: {material} {color}\n"
        f"Total: ₡{precio:,.0f}"
    )


def notify_stock_agotado(material: str, color: str) -> None:
    """Notify the owner when a material's stock reaches zero."""
    _send(f"🚨 Stock AGOTADO\n{material} {color}")


def notify_stock_bajo(material: str, color: str, stock: int) -> None:
    """Notify the owner when a material's stock drops below LOW_STOCK_THRESHOLD."""
    _send(f"⚠️ Stock bajo\n{material} {color} — {stock} unidades restantes")


def notify_escalamiento(razon: str, conv_id: str) -> None:
    """Notify the owner when the agent escalates a conversation.

    Includes the conversation UUID so the owner can look it up in the admin panel.
    No client PII is included — only the conversation ID.
    """
    _send(f"🔔 Escalamiento requerido\nConversación: {conv_id}\nMotivo: {razon}")


def notify_delivered(reference: str) -> None:
    """Notify the owner when they mark an order as delivered in the admin panel."""
    _send(f"✅ Orden entregada: {reference}")
