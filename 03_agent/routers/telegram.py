"""
routers/telegram.py — Telegram message handler and bot registration.

This module is the entry point for every message the bot receives from clients.
It orchestrates the full per-message flow:

  1. Hash the Telegram ID and look up (or create) the customer record.
  2. Enforce the consent gate (Ley 8968): no processing until the client accepts.
  3. Redact PII from the message before it touches Redis.
  4. Load conversation history from Redis.
  5. Get or create the active conversation record in PostgreSQL.
  6. Call the LLM tool loop and receive the agent's reply.
  7. Append the reply to history and save back to Redis with a refreshed TTL.
  8. Send the reply to the client via Telegram.

The agent never sees the raw Telegram user ID. It works exclusively with the
customer UUID from PostgreSQL.
"""

import os
import logging
import asyncpg
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes

from services import privacy, redis as redis_svc
from services import orders as orders_svc
from agent import llm
from agent.tools import dispatch as tool_dispatch

logger = logging.getLogger(__name__)

# Words and phrases the bot accepts as affirmative consent.
# Lowercase comparison is applied before checking this set.
_CONSENT_KEYWORDS = {"sí", "si", "sí.", "si.", "acepto", "ok", "claro", "de acuerdo"}


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Process a single incoming Telegram message end-to-end."""

    # Retrieve the shared PostgreSQL pool injected during bot startup.
    pool: asyncpg.Pool = context.application.bot_data["db_pool"]
    telegram_id: int = update.effective_user.id
    text: str = update.message.text or ""

    # ── Step 1: Customer lookup / creation ────────────────────────────────────
    # Hash the Telegram ID so we never store the raw numeric ID (Ley 8968).
    tid_hash = privacy.hash_telegram_id(telegram_id)

    customer = await pool.fetchrow(
        "SELECT id, consent FROM customers WHERE telegram_id_hash = $1 AND deleted_at IS NULL",
        tid_hash,
    )

    if customer is None:
        # First message from this user — create a new customer record.
        # Only the hash is stored at this point; PII is collected later if needed.
        customer_id = str(await pool.fetchval(
            "INSERT INTO customers (telegram_id_hash) VALUES ($1) RETURNING id",
            tid_hash,
        ))
        consent = False
    else:
        customer_id = str(customer["id"])
        consent = customer["consent"]

    # ── Step 2: Consent gate (INAMOVIBLE — Ley 8968) ─────────────────────────
    # No message is processed, no history is stored, and no LLM is called
    # until the client explicitly consents. This is a legal requirement.
    if not consent:
        if text.strip().lower() in _CONSENT_KEYWORDS:
            # Client accepted — record consent with timestamp.
            await pool.execute(
                "UPDATE customers SET consent = TRUE, consent_at = NOW() WHERE id = $1",
                customer_id,
            )
            await update.message.reply_text(
                "¡Gracias! Ya podés contarme en qué te puedo ayudar. 😊"
            )
        else:
            # Show the consent request on every message until accepted.
            await update.message.reply_text(
                "¡Hola! Soy Imprex, el asistente de impresión 3D.\n\n"
                "Antes de continuar, necesito informarte que procesaremos algunos de tus "
                "datos personales para gestionar tu pedido, conforme a la "
                "Ley 8968 de Protección de Datos Personales de Costa Rica.\n\n"
                "¿Aceptás? Respondé *Sí* para continuar.",
                parse_mode="Markdown",
            )
        return   # Stop processing — no further action until consent is given

    # ── Step 3: PII redaction ─────────────────────────────────────────────────
    # Scan the raw message for personal data and replace it with [REDACTADO]
    # before the text is written anywhere. This protects against clients who
    # voluntarily share their name, phone number, or address in chat.
    clean_text = privacy.redact_pii(text)

    # ── Step 4: Conversation record ───────────────────────────────────────────
    # Find the most recent active conversation for this customer, or create one.
    # The redis_key links this PostgreSQL record to the Redis history key.
    conv = await pool.fetchrow(
        "SELECT id FROM conversations WHERE customer_id = $1 AND status = 'active'"
        " ORDER BY started_at DESC LIMIT 1",
        customer_id,
    )
    if conv is None:
        redis_key = f"conversation:{customer_id}"
        conv_id = str(await pool.fetchval(
            "INSERT INTO conversations (customer_id, redis_key) VALUES ($1, $2) RETURNING id",
            customer_id,
            redis_key,
        ))
    else:
        conv_id = str(conv["id"])

    # ── Step 5: Load history and append current message ───────────────────────
    # History is a list of {role, content} dicts compatible with the OpenAI
    # message format. The redacted message is appended — never the raw text.
    history = await redis_svc.load_history(customer_id)
    history.append({"role": "user", "content": clean_text})

    # ── Step 6: Tool executor closure ─────────────────────────────────────────
    # Wraps tool_dispatch with the context variables (pool, customer_id, etc.)
    # so the LLM loop (llm.py) only needs to pass tool name and args.
    async def execute_tool(name: str, args: dict) -> dict:
        return await tool_dispatch(
            name,
            args,
            pool=pool,
            customer_id=customer_id,
            conversation_id=conv_id,
            bot=context.bot,
        )

    # ── Step 7: LLM loop ──────────────────────────────────────────────────────
    try:
        reply = await llm.run_agent_loop(history, execute_tool)
    except Exception:
        # Log the full traceback but send a safe error message to the client.
        # Using customer_id (not Telegram ID) in logs to avoid storing PII.
        logger.exception("Error en LLM loop — customer_id=%s", customer_id)
        await update.message.reply_text(
            "Tuve un problema procesando tu mensaje. Por favor intentá de nuevo en un momento."
        )
        return

    # ── Step 8: Persist updated history ──────────────────────────────────────
    history.append({"role": "assistant", "content": reply})
    ttl = int(os.environ.get("REDIS_CONVERSATION_TTL", "86400"))
    # setex resets the TTL to 24h on every message, so conversations that are
    # actively used never expire mid-session.
    await redis_svc.save_history(customer_id, history, ttl)

    # Keep the conversation record's updated_at current for admin visibility.
    await pool.execute(
        "UPDATE conversations SET updated_at = NOW() WHERE id = $1", conv_id
    )

    # ── Step 9: Reply to client ───────────────────────────────────────────────
    await update.message.reply_text(reply)


def register_handlers(app: Application, db_pool: asyncpg.Pool) -> None:
    """Attach the message handler to the bot and inject the db pool.

    Filters: TEXT only, non-command messages (commands start with '/').
    The pool is stored in bot_data so it's accessible inside handle_message
    via context.application.bot_data["db_pool"].
    """
    app.bot_data["db_pool"] = db_pool
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
