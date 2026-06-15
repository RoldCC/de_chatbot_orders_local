# 02_db — Context

## Purpose

This layer owns the full data model. It defines the PostgreSQL schema, seed data, and all migrations. It also documents Redis usage conventions. No application logic lives here — only data structure definitions.

---

## What this layer does

- Defines all PostgreSQL tables, constraints, indexes, and relationships.
- Provides initial seed data for materials (the starting catalog for the business).
- Manages schema evolution via Alembic migrations.
- Documents Redis key conventions and TTL rules.

---

## Design Decisions

**Why PostgreSQL and not a NoSQL database for orders?**
Orders require ACID transactions. When N clients request the same material simultaneously, `SELECT FOR UPDATE` serializes access to the stock row — the first M requests succeed, the rest are rejected cleanly. No NoSQL database handles this as natively or reliably.

**Why Redis for conversation history and not PostgreSQL?**
Each incoming message triggers a full history read to pass context to the LLM. At 100+ concurrent conversations that is 100+ reads per second on a hot path. Redis serves these from memory at ~0.1ms vs ~5–10ms for PostgreSQL. Additionally, Redis TTL automatically expires conversations after 24 hours — no cron jobs needed.

**Why is there no payment table?**
Payment is cash on delivery, handled directly between the business owner and the client. It is intentionally outside the system scope. The `orders` table has a `delivered_at` timestamp that the owner marks when delivery and payment are complete.

**Why UUIDs as primary keys everywhere?**
UUIDs prevent sequential ID enumeration (a security concern) and allow future distribution across nodes without collision.

**Why encrypt at the field level instead of the whole database?**
Full-disk encryption protects against physical theft but not against a compromised application. Field-level AES-256-GCM encryption means that even if an attacker reads the database directly, PII fields are ciphertext. The application decrypts only when explicitly needed, and only in `03_agent/services/privacy.py`.

**Why store `telegram_id_hash` instead of the raw Telegram ID?**
To look up a customer by their Telegram ID without storing it in plaintext. A SHA-256 hash is sufficient for lookup — it cannot be reversed to the original ID.

---

## PostgreSQL Tables

| Table | Purpose |
|-------|---------|
| `customers` | Client registry. PII encrypted. Soft-deletable. SCD Type 2 versioning. |
| `conversations` | Pointer to Redis conversation history. |
| `materials` | Material catalog with real-time stock. ACID-protected. |
| `orders` | Full print specs and status lifecycle. |
| `order_status_log` | Immutable audit trail of every status change. |
| `stock_alerts` | Records when stock hits zero or low threshold. |

### customers — SCD Type 2 columns (added in migration 002)

| Column | Type | Purpose |
|--------|------|---------|
| `valid_from` | TIMESTAMP NOT NULL | When this version became active |
| `valid_to` | TIMESTAMP NULL | When this version was superseded (NULL = still current) |
| `is_current` | BOOLEAN NOT NULL | True for the active version only |
| `version` | INTEGER NOT NULL | Monotonically increasing per customer (starts at 1) |

Partial unique index `idx_customers_current ON customers (telegram_id_hash) WHERE is_current = TRUE` enforces at most one active row per customer at the DB level.

When a customer updates their PII: current row is closed (`valid_to = NOW()`, `is_current = FALSE`), new row is inserted with `version + 1`. Orders and conversations FK to the version row that was current when they were created — historical integrity is preserved without backfill.

Right to erasure: `DELETE /admin/customers/{id}` erases **all version rows** by resolving `telegram_id_hash` from the supplied id and wiping every row sharing that hash.

## Order Status Flow

```
pending → confirmed → printing → ready → delivered
confirmed → cancelled
confirmed → on_hold
```

---

## Redis Key Conventions

| Key pattern | Value | TTL |
|-------------|-------|-----|
| `conversation:{customer_uuid}` | JSON array of `{role, content}` objects | 24 hours |

- No PII in Redis values. Presidio scans every message before storage. Detected PII is replaced with `[REDACTADO]`.
- Redis is append-only from the application's perspective — the agent always reads the full history and appends the new turn.

---

## Files in this folder

| File | Purpose |
|------|---------|
| `schema.sql` | Full DDL — all tables, indexes, constraints (source of truth) |
| `seed_materials.sql` | Initial material catalog (PLA, PETG, ABS, TPU variants) |
| `migrations/001_initial.py` | Alembic migration: full initial schema |
| `migrations/002_customers_scd2.py` | Alembic migration: adds SCD2 columns to customers; backfills existing rows |
| `validation_report.md` | Schema/endpoint/security audit (generated in Part 5) |

---

## Key constraints (from CLAUDE_LAW.md)

- `SELECT FOR UPDATE` is mandatory on any query that reads `materials.stock_unidades` before an update in the same transaction.
- Every `orders.status` change must also insert a row in `order_status_log`. No exceptions.
- `customers.deleted_at` is the soft-delete mechanism. Hard deletes are not permitted — orders must remain for accounting.
- All `_enc` fields are `BYTEA` type. Never `VARCHAR` or `TEXT` for encrypted data.

---

## Tasks for this layer

- [x] Write `schema.sql` with all tables, FK constraints, and indexes.
- [x] Write `seed_materials.sql` with PLA, PETG, ABS, TPU variants.
- [x] Write Alembic `001_initial.py` migration matching the schema.
- [x] Write Alembic `002_customers_scd2.py` adding SCD2 columns to customers.
- [ ] Verify migrations run cleanly against a fresh PostgreSQL container.
- [ ] Verify `SELECT FOR UPDATE` behavior with two concurrent transactions on `materials`.
