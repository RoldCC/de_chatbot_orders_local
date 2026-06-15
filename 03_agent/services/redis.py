"""
redis.py — Conversation history storage using Redis.

Each active conversation is stored as a JSON array of message dicts:
  [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}, ...]

Key format: "conversation:{customer_uuid}"
TTL: 24 hours (REDIS_CONVERSATION_TTL env var, default 86400 seconds).

Design decisions:
- No PII is stored here. All messages are scanned by Presidio (privacy.py)
  before being appended to the history.
- Redis is treated as a pure cache: if a key expires, the conversation starts
  fresh. Historical messages are not needed after 24 hours for order purposes.
- decode_responses=True: Redis returns str instead of bytes, which matches the
  json.loads / json.dumps flow without extra decoding steps.
"""

import json
import os
import redis.asyncio as aioredis

# Module-level client, initialized once on app startup via init_redis().
# None until init_redis() is called.
_client: aioredis.Redis | None = None


async def init_redis() -> None:
    """Create and store the async Redis client.

    Called once during FastAPI lifespan startup (main.py). Must be called
    before any other function in this module is used.
    """
    global _client
    _client = aioredis.Redis(
        host=os.environ["REDIS_HOST"],
        port=int(os.environ.get("REDIS_PORT", "6379")),
        decode_responses=True,   # Return str, not bytes
    )


async def close_redis() -> None:
    """Gracefully close the Redis connection during app shutdown."""
    if _client:
        await _client.aclose()


def _key(customer_id: str) -> str:
    """Build the Redis key for a given customer UUID."""
    return f"conversation:{customer_id}"


async def load_history(customer_id: str) -> list[dict]:
    """Load the full conversation history for a customer from Redis.

    Returns an empty list if no history exists (new conversation or TTL expired).
    """
    raw = await _client.get(_key(customer_id))
    return json.loads(raw) if raw else []


async def save_history(customer_id: str, history: list[dict], ttl: int) -> None:
    """Persist the conversation history and reset its TTL.

    setex atomically sets the value and the expiration in a single command,
    ensuring the TTL is always reset to the full duration on every message,
    not just on creation.

    ensure_ascii=False preserves Spanish characters (tildes, ñ) in the JSON.
    """
    await _client.setex(_key(customer_id), ttl, json.dumps(history, ensure_ascii=False))


async def delete_history(customer_id: str) -> None:
    """Delete the conversation history for a customer (e.g. on soft-delete)."""
    await _client.delete(_key(customer_id))


async def ping() -> None:
    """Ping Redis to verify the connection is alive. Raises on failure."""
    await _client.ping()
