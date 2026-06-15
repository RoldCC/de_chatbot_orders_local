"""
main.py — FastAPI application entry point.

Initializes all shared resources (PostgreSQL pool, Redis client, Telegram bot)
on startup and tears them down cleanly on shutdown using FastAPI's lifespan
context manager.

Startup order matters:
  1. PostgreSQL pool — required by the Telegram bot handler and REST endpoints.
  2. Redis client — required by the Telegram bot handler.
  3. Telegram bot — depends on the pool being ready before registering handlers.

The bot runs in long-polling mode: it makes outgoing HTTP requests to Telegram's
getUpdates endpoint. No public URL or webhook configuration is needed, which
makes local development and VPS deployment identical.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from telegram.ext import Application

from routers.telegram import register_handlers
from routers import orders as orders_router
from routers import materials as materials_router
from routers import customers as customers_router
from routers import admin_chat as admin_chat_router
from services import redis as redis_svc

logging.basicConfig(level=logging.INFO)


def _pg_dsn() -> str:
    """Build the asyncpg connection string from environment variables."""
    return (
        f"postgresql://{os.environ['POSTGRES_USER']}:{os.environ['POSTGRES_PASSWORD']}"
        f"@{os.environ['POSTGRES_HOST']}:{os.environ['POSTGRES_PORT']}/{os.environ['POSTGRES_DB']}"
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan handler: startup before yield, shutdown after yield.

    Everything before 'yield' runs on startup.
    Everything after 'yield' runs on shutdown (even if the app crashes).
    """

    # ── Startup ───────────────────────────────────────────────────────────────

    # Create the PostgreSQL connection pool. asyncpg pools are safe to share
    # across concurrent coroutines — each acquires a connection from the pool
    # and releases it when done. Stored on app.state so FastAPI route handlers
    # can access it via request.app.state.db.
    pool = await asyncpg.create_pool(_pg_dsn())
    app.state.db = pool

    # Initialize the Redis client (module-level singleton in services/redis.py).
    await redis_svc.init_redis()

    # Build the Telegram bot application and register the message handler.
    # bot_data["db_pool"] makes the pool available inside handler functions
    # via context.application.bot_data["db_pool"].
    bot_app = (
        Application.builder()
        .token(os.environ["TELEGRAM_BOT_TOKEN"])
        .build()
    )
    register_handlers(bot_app, pool)

    # Initialize the bot (sets up internal state) and start its event loop.
    await bot_app.initialize()
    await bot_app.start()

    # start_polling() is a blocking coroutine; wrapping it in create_task()
    # runs it concurrently alongside FastAPI's ASGI server without blocking startup.
    poll_task = asyncio.create_task(bot_app.updater.start_polling())

    yield  # Application is running — handle requests here

    # ── Shutdown ──────────────────────────────────────────────────────────────

    # Cancel the polling task and give it 5 seconds to finish gracefully.
    poll_task.cancel()
    try:
        await asyncio.wait_for(poll_task, timeout=5.0)
    except (asyncio.CancelledError, asyncio.TimeoutError):
        pass

    # Stop the bot in order: updater first, then application, then full shutdown.
    await bot_app.updater.stop()
    await bot_app.stop()
    await bot_app.shutdown()

    # Close Redis and PostgreSQL connections cleanly.
    await redis_svc.close_redis()
    await pool.close()


# ── FastAPI application ───────────────────────────────────────────────────────
app = FastAPI(title="Imprex Agent", lifespan=lifespan)

# REST endpoints: existing /api/orders/* routes
app.include_router(orders_router.router)
# Admin-protected order routes: /admin/orders/*, /admin/notifications/*
app.include_router(orders_router.admin_router)
# Client-facing order route: /orders/{reference}
app.include_router(orders_router.public_router)
# Material catalog: GET /materials, GET /materials/{id}, PATCH /admin/materials/{id}/stock
app.include_router(materials_router.router)
# Customer management: GET/DELETE /admin/customers/*, GET /admin/customers/{id}/decrypt
app.include_router(customers_router.router)
# Admin chat: POST /admin/chat (LLM agent with admin tools and system prompt)
app.include_router(admin_chat_router.router)


@app.get("/health")
async def health() -> JSONResponse:
    """Liveness + readiness probe for Docker health checks and the monitor service.

    Returns HTTP 200 with {status: healthy} when both PostgreSQL and Redis are
    reachable. Returns HTTP 503 with {status: degraded} if either is down.
    The 'agent' field is always 'ok' — if this endpoint responds at all, the
    FastAPI process itself is running.
    """
    result: dict[str, str] = {"agent": "ok", "postgres": "fail", "redis": "fail"}
    try:
        await app.state.db.fetchval("SELECT 1")
        result["postgres"] = "ok"
    except Exception:
        pass
    try:
        await redis_svc.ping()
        result["redis"] = "ok"
    except Exception:
        pass
    all_ok = result["postgres"] == "ok" and result["redis"] == "ok"
    result["status"] = "healthy" if all_ok else "degraded"
    return JSONResponse(result, status_code=200 if all_ok else 503)
