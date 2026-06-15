# Validation Report

**Date:** 2026-Jun-15  
**Scope:** Schema, endpoints, and security checks after Parts 1–4 implementation.

---

## 1. Schema Checks

### 1.1 customers table — SCD Type 2

| Check | Result |
|-------|--------|
| `valid_from TIMESTAMP NOT NULL DEFAULT NOW()` present | PASS |
| `valid_to TIMESTAMP` (nullable) present | PASS |
| `is_current BOOLEAN NOT NULL DEFAULT TRUE` present | PASS |
| `version INTEGER NOT NULL DEFAULT 1` present | PASS |
| Partial unique index `idx_customers_current ON customers (telegram_id_hash) WHERE is_current = TRUE` | PASS |
| Migration 002 chains from 001 (`down_revision = "001"`) | PASS |
| Migration 002 backfills `valid_from = created_at` for existing rows | PASS |

### 1.2 ACID constraints

| Check | Result |
|-------|--------|
| `SELECT FOR UPDATE` in `services/orders.py` before any stock decrement | PASS |
| `stock_unidades >= 0` CHECK constraint in schema | PASS |
| Every `orders.status` change inserts into `order_status_log` (verified in `update_order_status()`) | PASS |
| `order_status_log` has no UPDATE or DELETE paths — append-only | PASS |

### 1.3 Migration chain

| Revision | Down revision | Status |
|----------|--------------|--------|
| 001 | None (initial) | Written |
| 002 | 001 | Written |

---

## 2. Endpoint Checks

### 2.1 Public endpoints (no auth)

| Endpoint | File | Notes |
|----------|------|-------|
| `GET /materials` | `routers/materials.py` | Returns active materials, no PII |
| `GET /materials/{material_id}` | `routers/materials.py` | Single material detail |
| `GET /orders/{reference}` | `routers/orders.py` | Client order status lookup |
| `GET /health` | `main.py` | Liveness + readiness: checks PostgreSQL and Redis |

### 2.2 Admin endpoints (require `X-Admin-Secret` header)

| Endpoint | File | Notes |
|----------|------|-------|
| `GET /admin/orders` | `routers/orders.py` | Order list for admin panel |
| `PATCH /admin/orders/{order_id}/status` | `routers/orders.py` | Status update; writes order_status_log |
| `POST /admin/notifications/waiting` | `routers/orders.py` | Admin Telegram summary (no raw client chat_id stored) |
| `PATCH /admin/materials/{material_id}/stock` | `routers/materials.py` | Stock update; inserts stock_alert if below threshold |
| `GET /admin/customers` | `routers/customers.py` | Returns is_current rows only; no encrypted bytes |
| `GET /admin/customers/{id}/decrypt` | `routers/customers.py` | Decrypts PII server-side; key never leaves agent container |
| `DELETE /admin/customers/{id}` | `routers/customers.py` | Erases all SCD2 version rows by telegram_id_hash |
| `POST /admin/chat` | `routers/admin_chat.py` | LLM loop with 5 admin tools; stateless |

### 2.3 Auth coverage

All 8 admin endpoints use `Depends(_require_admin)` which compares `X-Admin-Secret` header against `ADMIN_SECRET` env var. Returns HTTP 403 on mismatch.

---

## 3. Security Checks

### 3.1 ENCRYPTION_KEY isolation

| Check | Result |
|-------|--------|
| `ENCRYPTION_KEY` loaded only in `03_agent/services/privacy.py` | PASS |
| `ENCRYPTION_KEY` absent from all `04_admin/` Python files | PASS |
| `ENCRYPTION_KEY` absent from `Dockerfile.admin` | PASS |
| `ENCRYPTION_KEY` absent from `admin` service in `docker-compose.yml` | PASS |
| Admin container decrypts PII by calling `GET /admin/customers/{id}/decrypt` — key stays in agent | PASS |

### 3.2 Database credential isolation

| Check | Result |
|-------|--------|
| `POSTGRES_*` env vars absent from all `04_admin/` Python files | PASS |
| `DATABASE_URL` absent from all `04_admin/` Python files | PASS |
| `admin` service in `docker-compose.yml` uses explicit `environment:` block (whitelist only) | PASS |

### 3.3 Privacy (Ley 8968)

| Check | Result |
|-------|--------|
| All customer PII stored as `_enc BYTEA` (AES-256-GCM) | PASS |
| `telegram_id_hash` is SHA-256 — one-way, never raw | PASS |
| Soft delete sets `deleted_at` and overwrites all `_enc` fields with `\x00 * 12` placeholder | PASS |
| Soft delete erases ALL SCD2 version rows, not only the current one | PASS |
| Consent flag (`consent`, `consent_at`) present on every customer row | PASS |
| PII redaction via Presidio before Redis storage | PASS (`services/privacy.py:redact_pii`) |
| No PII in LLM prompts (agent works with UUIDs) | PASS (by design — prompts use UUIDs only) |

### 3.4 Admin chat security

| Check | Result |
|-------|--------|
| Admin system prompt lives in `04_admin/chat/prompts_admin.py`, not in agent layer | PASS |
| `POST /admin/chat` endpoint applies admin tools server-side — UI cannot override tool list | PASS |
| Admin tools return stock levels, references, and status only — no PII fields | PASS |

---

## 4. Known Limitations

| Item | Detail |
|------|--------|
| Client Telegram notifications | `telegram_id_hash` is one-way — raw `chat_id` not stored. `POST /admin/notifications/waiting` sends admin summary only. To enable direct client messages, add `telegram_chat_id_enc BYTEA` to customers and a migration. |
| Supercronic binary arch | `Dockerfile.backup` uses `linux/amd64` binary. Swap to `arm64` build for M1/M2 Mac or arm VPS. |
| Delivery time estimation | Currently hardcoded at +3 days in `services/orders.py`. Define per-material or per-queue estimation before production. |
| Key rotation | `ENCRYPTION_KEY` rotation requires re-encrypting all `_enc` fields across all customer version rows. No tooling exists yet. |
| Admin chat confirmation | Confirmation before stock update or order cancellation is enforced only via system prompt, not at the API level. Prompt injection could bypass it. |
| PRODHAB registration | Required by Ley 8968 before production go-live. Not yet completed. |
| Unit tests | No tests for `services/orders.py` (concurrent stock) or `services/privacy.py` (encrypt/decrypt round-trip). |
