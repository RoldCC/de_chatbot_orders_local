# 04_admin — Context

## Purpose

This layer is the owner's control panel. It provides visibility into all orders, materials, and customers, and allows the owner to update order statuses and manage stock. It also owns the Telegram notification logic that alerts the owner when the agent escalates or stock runs out.

---

## What this layer does

- Displays all orders with their current status and full print specs.
- Allows the owner to advance order status (printing → ready → delivered).
- Displays material catalog with real-time stock levels.
- Allows the owner to update stock quantities after restocking.
- Displays anonymized customer list (decrypts PII only for admin role).
- Sends Telegram notifications to the owner channel for:
  - New confirmed order
  - Stock at zero (agotado)
  - Stock below threshold (bajo)
  - Agent escalation request

---

## Design Decisions

**Why Streamlit and not a custom React/Vue frontend?**
The owner is a single user. Streamlit delivers a functional, data-focused admin panel in pure Python — same language as the rest of the project, no frontend build toolchain, no separate deployment. If requirements grow beyond what Streamlit can handle, migrating to a proper frontend is straightforward since the REST API already exists in `03_agent/routers/orders.py`.

**Why does the admin panel decrypt PII?**
The owner needs to see the client's name and contact information to coordinate delivery. This is a legitimate, consented use — the client agreed to this when providing consent. Decryption happens only in `pages/clientes.py` and only for authenticated admin sessions.

**Why does notification logic live here and not in `03_agent`?**
The agent sends notifications when it escalates (e.g. stock hit zero during a conversation). But the owner also needs notifications when they manually change an order status. Centralizing all notification logic in `04_admin/notifications/telegram.py` means there's one place to update message templates, one place to test, one place to add new notification types.

**Why does the admin panel use HTTP calls instead of importing from `03_agent`?**
The admin container runs as a separate Docker service with no access to `ENCRYPTION_KEY` or `POSTGRES_*` credentials. All database reads and all encryption/decryption happen inside the agent container. The admin panel communicates exclusively via HTTP to `http://agent:8000` using sync httpx. This enforces the security boundary at the infrastructure level, not just at the code level.

**Why sync httpx and not async httpx in the admin panel?**
Streamlit does not support asyncio natively — calling `await` inside a page script causes a runtime error. All HTTP calls in `pages/` and `chat/` use sync `httpx.post` / `httpx.get` directly.

**Why is Streamlit behind Nginx with authentication?**
Streamlit has no built-in authentication. Without Nginx in front, anyone with the URL can access the admin panel. Nginx handles basic auth or can proxy to a simple token-based login page. This is a hard requirement — the admin panel must never be publicly accessible without credentials.

---

## Pages

| Page | Path | Purpose |
|------|------|---------|
| Órdenes | `pages/ordenes.py` | View all orders, filter by status, advance status |
| Materiales | `pages/materiales.py` | View stock, update quantities, see low-stock alerts |
| Clientes | `pages/clientes.py` | View anonymized client list, decrypt on demand |
| Chat operaciones | `chat/agent_admin.py` | Conversational LLM interface for stock and order management |

---

## Notification Types

| Trigger | Message to owner |
|---------|-----------------|
| New order confirmed | Order reference, material, specs, client UUID |
| Stock agotado | Material name, zero stock, link to materiales page |
| Stock bajo | Material name, current stock level |
| Agent escalation | Reason for escalation, conversation UUID, client UUID |
| Order delivered | Confirmation that owner marked as delivered |

---

## File Responsibilities

| File | Owns |
|------|------|
| `app.py` | Streamlit entry point, session auth check, sidebar navigation |
| `pages/ordenes.py` | Order list, status filter, status update (HTTP → agent) |
| `pages/materiales.py` | Material catalog, stock edit, alert display (HTTP → agent) |
| `pages/clientes.py` | Customer list (anonymized); decrypt-on-demand (HTTP → agent) |
| `notifications/telegram.py` | All Telegram messages to owner — single source of truth |
| `chat/prompts_admin.py` | Admin LLM system prompt — single source of truth for admin chat behavior |
| `chat/agent_admin.py` | Streamlit chat UI; prepends system prompt; calls POST /admin/chat |
| `requirements.txt` | Admin-only deps: streamlit, httpx, python-dotenv |

---

## Key constraints

- Authentication is required before any page renders. No unauthenticated access.
- `ENCRYPTION_KEY` is never present in this container. All decryption goes through the agent layer.
- `POSTGRES_*` credentials are never present in this container. All DB reads go through the agent layer.
- All HTTP calls to the agent use `X-Admin-Secret` header (sync httpx only — no async).
- PII decryption is triggered only by explicit admin action in `pages/clientes.py`.
- `notifications/telegram.py` must never include raw PII in notification messages — use order reference and customer UUID only.
- Admin system prompt lives in `chat/prompts_admin.py` — not in the agent layer.

---

## Tasks for this layer

- [x] Implement session-based auth check in `app.py`.
- [x] Build order list page with status filter and status advancement (HTTP → agent).
- [x] Build materials page with editable stock quantity and alert indicators (HTTP → agent).
- [x] Build clients page with anonymized view + decrypt-on-demand (HTTP → agent).
- [x] Build admin chat page with system prompt and conversation history.
- [ ] Implement all notification types in `notifications/telegram.py`.
- [ ] Verify Streamlit is only accessible through Nginx (not directly on port 8501).
- [ ] Verify PII is not visible on any page without explicit admin action.
