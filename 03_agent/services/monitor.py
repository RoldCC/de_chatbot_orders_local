"""
services/monitor.py — Infrastructure health monitor and alert sender.

When run directly (python monitor.py), polls agent, postgres, and redis on a
fixed interval. Sends one Telegram alert per failure event and a recovery
message on restore. Cooldown prevents duplicate alerts.

Also importable: send_alert(service_name, status, detail) is used by other
parts of the system to send infrastructure-level notifications.

No PII — messages contain service names and status strings only.
"""

import asyncio
import os
import time

import asyncpg
import httpx
import redis.asyncio as aioredis

# Tracks the Unix timestamp of the last alert per service.
# 0 (or missing) means the service was last seen healthy.
_last_alerted: dict[str, float] = {}


def send_alert(service_name: str, status: str, detail: str = "") -> None:
    """Send an infrastructure alert to the admin Telegram chat.

    Skips silently if tokens are not configured (e.g. local dev).
    Swallows network errors — a broken notification must never crash the caller.
    No PII: only service_name and status are sent.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "")
    if not token or not chat_id:
        return
    icon = "🔴" if status == "FALLO" else "🟢"
    text = f"{icon} [{service_name}] {status}" + (f"\n{detail}" if detail else "")
    try:
        httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=5,
        )
    except Exception:
        pass


def _handle_result(svc: str, ok: bool) -> None:
    """Send alert on first failure; send recovery message on restore."""
    now = time.time()
    cooldown = int(os.environ.get("MONITOR_ALERT_COOLDOWN_SECONDS", "1800"))
    last = _last_alerted.get(svc, 0)
    if not ok and (now - last) >= cooldown:
        send_alert(svc, "FALLO")
        _last_alerted[svc] = now
    elif ok and last > 0:
        send_alert(svc, "RECUPERADO")
        _last_alerted[svc] = 0


async def _check_agent() -> bool:
    try:
        async with httpx.AsyncClient() as c:
            r = await c.get("http://agent:8000/health", timeout=5)
            return r.status_code == 200
    except Exception:
        return False


async def _check_postgres() -> bool:
    try:
        dsn = (
            f"postgresql://{os.environ['POSTGRES_USER']}:{os.environ['POSTGRES_PASSWORD']}"
            f"@postgres:5432/{os.environ['POSTGRES_DB']}"
        )
        conn = await asyncpg.connect(dsn)
        await conn.close()
        return True
    except Exception:
        return False


async def _check_redis() -> bool:
    try:
        r = aioredis.from_url(f"redis://{os.environ.get('REDIS_HOST', 'redis')}:6379")
        await r.ping()
        await r.aclose()
        return True
    except Exception:
        return False


async def _loop() -> None:
    interval = int(os.environ.get("MONITOR_INTERVAL_SECONDS", "300"))
    while True:
        checks = {
            "agent": await _check_agent(),
            "postgres": await _check_postgres(),
            "redis": await _check_redis(),
        }
        for svc, ok in checks.items():
            _handle_result(svc, ok)
        await asyncio.sleep(interval)


if __name__ == "__main__":
    asyncio.run(_loop())
