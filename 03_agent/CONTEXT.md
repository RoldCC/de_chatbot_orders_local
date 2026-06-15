# 03_agent — Context

## Purpose

This is the core of the system. It handles all client-facing logic: receiving Telegram messages via WebSocket, managing conversation history, calling the LLM, executing tool calls, enforcing business rules, and writing to the database. All other layers exist to support this one.

---

## What this layer does

- Receives Telegram messages via persistent WebSocket connection (no polling, no ngrok).
- Retrieves conversation history from Redis and passes it to DeepSeek with each message.
- Calls the LLM with a structured system prompt that defines the agent's role and constraints.
- Executes tool calls returned by the LLM (`crear_orden`, `consultar_stock`, `calcular_precio`, `consultar_estado_orden`, `escalar_a_admin`).
- Enforces ACID stock transactions via `services/orders.py`.
- Encrypts and decrypts PII exclusively via `services/privacy.py`.
- Detects and redacts PII in messages before storing in Redis via Presidio.
- Sends Telegram notifications to the owner when escalation is needed.

---

## Design Decisions

**Why WebSockets and not webhooks + ngrok?**
WebSockets maintain a persistent connection — the server initiates and holds the connection to Telegram. No public URL needed, no ngrok, no tunnel dependency. More reliable for production and works from any VPS without extra configuration.

**Why is all LLM logic in `agent/` and all DB logic in `services/`?**
Separation of concerns. The `agent/` layer only knows about conversations and LLM calls. The `services/` layer only knows about the database and business rules. This makes both independently testable and prevents LLM prompt logic from leaking into database code.

**Why does the agent work with UUIDs and not customer names?**
PII never enters the LLM prompt. The agent identifies the customer by `customer_uuid` internally. If the LLM needs to reference the customer, it uses the order reference (e.g. `IMP-2026-0042`), not their name. This is a hard requirement from `CLAUDE_LAW.md` section 6.

**Why does the system prompt live only in `agent/prompts.py`?**
A single source of truth for agent behavior. Scattered prompt strings across files make the agent's behavior impossible to audit or update consistently.

**Why does `services/orders.py` own all stock logic exclusively?**
The `SELECT FOR UPDATE` pattern must be applied consistently. If stock checks were scattered across routers or agent files, it would be trivial to introduce a race condition. Centralizing it in one file makes the ACID constraint auditable.

**Why Presidio before Redis storage?**
The client may voluntarily mention their name, address, or phone during conversation. Redis must not store this — it would be unencrypted PII in memory with no access controls. Presidio detects and replaces it with `[REDACTADO]` before the message is written to Redis.

---

## Client Tools (tool calling — `agent/tools.py`)

| Tool | Trigger | What it does |
|------|---------|--------------|
| `consultar_stock` | Client asks about a material | Returns available materials and stock from DB |
| `calcular_precio` | Specs are confirmed | Calculates price from weight, material, infill |
| `crear_orden` | Client confirms quotation | ACID transaction: checks stock, decrements, inserts order |
| `consultar_estado_orden` | Client asks for order status | Returns current status + estimated delivery |
| `escalar_a_admin` | Complex request, out of scope | Notifies owner via Telegram, pauses agent response |

## Admin Tools (tool calling — `agent/tools_admin.py`)

| Tool | What it does |
|------|--------------|
| `consultar_materiales` | Lists all active materials with stock level and alert flag |
| `consultar_ordenes` | Lists orders, optionally filtered by status |
| `buscar_orden` | Fetches one order by human-readable reference (IMP-YYYY-NNNN) |
| `actualizar_stock` | Updates material stock; inserts stock_alert if below LOW_STOCK_THRESHOLD |
| `cambiar_estado_orden` | Changes order status + writes order_status_log atomically |

---

## Agent Escalation Rules

The agent must call `escalar_a_admin` when:
- Client uploads or references a design file (STL, CAD, PNG for conversion).
- Quotation exceeds `MAX_PRICE_BEFORE_ESCALATION` from `.env`.
- Material stock hits zero mid-conversation.
- Client asks about something outside the defined scope (payments, refunds, custom agreements).
- Client explicitly requests to speak with a human.

---

## Conversation Flow (happy path)

```
1. New message received via WebSocket
2. Fetch or create customer record (by telegram_id_hash)
3. Load conversation history from Redis
4. Scan message for PII with Presidio → redact if found
5. Append redacted message to history
6. Call DeepSeek with system prompt + full history
7. If LLM returns tool call → execute tool → append result to history → call LLM again
8. Send LLM text response to client via Telegram
9. Save updated history to Redis (TTL reset to 24h)
```

---

## File Responsibilities

| File | Owns |
|------|------|
| `main.py` | FastAPI app init, lifespan, router registration, `GET /health` |
| `routers/telegram.py` | Telegram long-polling handler, message receive/send |
| `routers/orders.py` | REST endpoints: client order lookup, admin order list + status update, waiting-list notification |
| `routers/materials.py` | `GET /materials`, `GET /materials/{id}`, `PATCH /admin/materials/{id}/stock` |
| `routers/customers.py` | `GET /admin/customers`, `GET /admin/customers/{id}/decrypt`, `DELETE /admin/customers/{id}` |
| `routers/admin_chat.py` | `POST /admin/chat` — LLM agent with admin tools; stateless; auth via X-Admin-Secret |
| `agent/llm.py` | DeepSeek API calls, message formatting, tool result handling (client tools) |
| `agent/tools.py` | Client tool definitions and dispatcher |
| `agent/tools_admin.py` | Admin tool definitions (5 tools) and dispatcher; calls services layer |
| `agent/prompts.py` | Client system prompt — single source of truth |
| `services/orders.py` | ACID order creation, stock decrement, status updates, list/get by reference |
| `services/materials.py` | Material catalog queries (`list_active_materials`) |
| `services/privacy.py` | AES-256-GCM encrypt/decrypt, `update_customer()` SCD2 versioning, PII redaction |
| `services/redis.py` | Conversation history read/write, TTL management, `ping()` |
| `services/monitor.py` | Health poll loop + Telegram alert sender (runs as standalone process in monitor container) |
| `models/` | Pydantic models for request/response validation |

---

## Key constraints (from CLAUDE_LAW.md)

- `services/privacy.py` is the only file allowed to call `encrypt()` / `decrypt()`.
- No PII in LLM prompts. Ever.
- No stock logic outside `services/orders.py`.
- No prompt strings outside `agent/prompts.py`.
- Every tool call result must be appended to conversation history before the next LLM call.
- WebSocket handler must validate Telegram token on every message.

---

## Key constraints

- `services/privacy.py` is the only file allowed to call `encrypt()` / `decrypt()`.
- No PII in LLM prompts. Ever.
- No stock logic outside `services/orders.py`.
- Client system prompt lives only in `agent/prompts.py`. Admin system prompt lives only in `04_admin/chat/prompts_admin.py`.
- `POST /admin/chat` endpoint is stateless — system prompt is prepended by the admin UI before the HTTP call.
- All admin endpoints require `X-Admin-Secret` header.

## Tasks for this layer

- [x] Implement Telegram long-polling in `routers/telegram.py`.
- [x] Write client system prompt in `agent/prompts.py`.
- [x] Implement DeepSeek tool calling loop in `agent/llm.py`.
- [x] Implement all 5 client tools in `agent/tools.py`.
- [x] Implement ACID order creation with `SELECT FOR UPDATE` in `services/orders.py`.
- [x] Implement AES-256-GCM encrypt/decrypt in `services/privacy.py`.
- [x] Implement Presidio PII scan + redaction in `services/privacy.py`.
- [x] Implement Redis history read/write with TTL in `services/redis.py`.
- [x] Add `GET /health` endpoint to `main.py`.
- [x] Add material, customer, and admin-chat routers.
- [x] Implement 5 admin tools in `agent/tools_admin.py`.
- [x] Implement `update_customer()` SCD2 versioning in `services/privacy.py`.
- [ ] Write unit tests for `services/orders.py` (concurrent stock scenario).
- [ ] Write unit tests for `services/privacy.py` (encrypt → store → decrypt round trip).
