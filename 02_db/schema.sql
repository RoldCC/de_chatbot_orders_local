-- ── Extension ─────────────────────────────────────────────────────────────────
-- pgcrypto provides gen_random_uuid() used as the default for every PK.
-- UUIDs prevent sequential ID enumeration, which is a security concern for
-- a public-facing API (a client cannot guess another client's order ID).
CREATE EXTENSION IF NOT EXISTS "pgcrypto";


-- ── customers ─────────────────────────────────────────────────────────────────
-- Stores one row per Telegram user. All personally identifiable information
-- (PII) is encrypted at the field level using AES-256-GCM before storage.
-- The agent layer never sees decrypted PII — only the admin panel does, on demand.
CREATE TABLE IF NOT EXISTS customers (
    id               UUID        PRIMARY KEY DEFAULT gen_random_uuid(),

    -- The Telegram user ID is stored as a one-way SHA-256 hash so we can do
    -- exact lookups ("is this Telegram user already registered?") without ever
    -- storing the raw numeric ID in plaintext.
    telegram_id_hash VARCHAR(64) NOT NULL UNIQUE,

    -- _enc suffix: these fields hold AES-256-GCM ciphertext (nonce + ciphertext)
    -- stored as BYTEA. Never VARCHAR or TEXT for encrypted data — those types
    -- impose encoding constraints that corrupt arbitrary binary data.
    nombre_enc       BYTEA,
    email_enc        BYTEA,
    telefono_enc     BYTEA,
    direccion_enc    BYTEA,

    -- Explicit consent flag required by Ley 8968 (Costa Rica data protection).
    -- The bot requests consent on the first message; this is set to TRUE only
    -- when the client explicitly agrees. consent_at records when they agreed.
    consent          BOOLEAN     NOT NULL DEFAULT FALSE,
    consent_at       TIMESTAMP,

    -- Soft delete for the right to erasure (derecho al olvido, Ley 8968).
    -- We never hard-delete customers because orders must be retained for
    -- accounting purposes. Instead we set deleted_at and overwrite _enc fields
    -- with a placeholder. The agent skips rows where deleted_at IS NOT NULL.
    deleted_at       TIMESTAMP,

    created_at       TIMESTAMP   NOT NULL DEFAULT NOW(),

    -- SCD Type 2: tracks the full history of customer data changes.
    -- When data changes, the current row is closed (valid_to = NOW(),
    -- is_current = FALSE) and a new row is inserted with version + 1.
    -- Orders and conversations keep their FK pointing to the version row
    -- that was current when they were created — history is never lost.
    valid_from       TIMESTAMP   NOT NULL DEFAULT NOW(),
    valid_to         TIMESTAMP,                            -- NULL = still current
    is_current       BOOLEAN     NOT NULL DEFAULT TRUE,
    version          INTEGER     NOT NULL DEFAULT 1
);

-- Index for the most frequent query: "look up customer by their Telegram hash".
-- This runs on every single incoming message, so it must be fast.
CREATE INDEX IF NOT EXISTS idx_customers_telegram_id_hash ON customers (telegram_id_hash);

-- Partial unique index: enforces that only one row per telegram_id_hash can
-- have is_current = TRUE at any moment. Postgres enforces this at INSERT/UPDATE
-- time, so two concurrent version-bumps cannot both claim is_current = TRUE.
CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_current ON customers (telegram_id_hash) WHERE is_current = TRUE;


-- ── materials ─────────────────────────────────────────────────────────────────
-- Source of truth for the material catalog and stock levels.
-- stock_unidades is the critical field: it is read and decremented inside an
-- ACID transaction with SELECT FOR UPDATE to prevent race conditions.
CREATE TABLE IF NOT EXISTS materials (
    id               UUID           PRIMARY KEY DEFAULT gen_random_uuid(),
    nombre           VARCHAR(100)   NOT NULL,   -- e.g. 'PLA', 'PETG', 'ABS', 'TPU'
    color            VARCHAR(50)    NOT NULL,   -- e.g. 'Blanco', 'Negro', 'Rojo'
    acabado          VARCHAR(50),               -- e.g. 'liso', 'texturizado'

    -- CHECK constraint enforces non-negative stock at the DB level.
    -- This is the last line of defense; the application also checks before decrementing.
    stock_unidades   INTEGER        NOT NULL DEFAULT 0 CHECK (stock_unidades >= 0),

    precio_por_gramo DECIMAL(10,4)  NOT NULL,   -- Price per gram in CRC (Costa Rican colón)
    descripcion      VARCHAR(500),
    activo           BOOLEAN        NOT NULL DEFAULT TRUE,  -- soft-disable without deleting
    updated_at       TIMESTAMP      NOT NULL DEFAULT NOW()
);


-- ── conversations ─────────────────────────────────────────────────────────────
-- Acts as a pointer between a customer and their Redis conversation history.
-- Message content is NOT stored in PostgreSQL — only in Redis (TTL 24h, no PII).
-- This table exists for audit purposes and to allow the admin to see how many
-- active conversations are running.
CREATE TABLE IF NOT EXISTS conversations (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID         NOT NULL REFERENCES customers (id),

    -- The Redis key where the JSON message history array is stored.
    -- Format: "conversation:{customer_uuid}"
    redis_key   VARCHAR(200) NOT NULL,

    status      VARCHAR(20)  NOT NULL DEFAULT 'active',  -- 'active' | 'closed'
    started_at  TIMESTAMP    NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMP    NOT NULL DEFAULT NOW()       -- bumped on every message
);

CREATE INDEX IF NOT EXISTS idx_conversations_customer_id ON conversations (customer_id);


-- ── orders ────────────────────────────────────────────────────────────────────
-- Full print job specification. Created by the agent after the client confirms
-- a quotation. The reference field (e.g. IMP-2026-0042) is the human-readable
-- identifier communicated to the client.
CREATE TABLE IF NOT EXISTS orders (
    id              UUID           PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id     UUID           NOT NULL REFERENCES customers (id),
    conversation_id UUID           REFERENCES conversations (id),   -- nullable: admin-created orders
    material_id     UUID           NOT NULL REFERENCES materials (id),

    -- Human-readable reference communicated to the client and owner.
    -- Format: IMP-{year}-{4-digit sequence}. Must be unique across all orders.
    reference       VARCHAR(20)    NOT NULL UNIQUE,

    -- Physical dimensions of the piece in centimeters.
    alto_cm         DECIMAL(8,2)   NOT NULL,
    ancho_cm        DECIMAL(8,2)   NOT NULL,
    largo_cm        DECIMAL(8,2)   NOT NULL,

    cantidad        INTEGER        NOT NULL DEFAULT 1 CHECK (cantidad > 0),
    infill_pct      INTEGER        NOT NULL CHECK (infill_pct BETWEEN 1 AND 100),
    acabado         VARCHAR(50),

    -- Calculated at order creation time from dimensions, infill, and material price.
    peso_gramos     DECIMAL(10,2),
    precio_total    DECIMAL(10,2),

    -- Status lifecycle: pending → confirmed → printing → ready → delivered
    -- Side exits: confirmed → cancelled | confirmed → on_hold
    status          VARCHAR(20)    NOT NULL DEFAULT 'pending',
    estimated_at    TIMESTAMP,     -- Estimated delivery date set at order creation
    delivered_at    TIMESTAMP,     -- Set when owner marks as delivered in admin panel
    created_at      TIMESTAMP      NOT NULL DEFAULT NOW(),

    CONSTRAINT orders_status_check CHECK (
        status IN ('pending','confirmed','printing','ready','delivered','cancelled','on_hold')
    )
);

-- Indexes cover the most common admin and agent query patterns.
CREATE INDEX IF NOT EXISTS idx_orders_customer_id  ON orders (customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_material_id  ON orders (material_id);
CREATE INDEX IF NOT EXISTS idx_orders_status       ON orders (status);    -- filter by status in admin
CREATE INDEX IF NOT EXISTS idx_orders_reference    ON orders (reference); -- lookup by reference


-- ── order_status_log ──────────────────────────────────────────────────────────
-- Immutable audit trail. Every status change — by the agent OR by the admin —
-- must insert a row here. This is enforced in services/orders.py, never silently
-- updated. The log is append-only; no rows are ever deleted or updated.
CREATE TABLE IF NOT EXISTS order_status_log (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id        UUID        NOT NULL REFERENCES orders (id),
    status_anterior VARCHAR(20),             -- NULL for the first 'pending' entry
    status_nuevo    VARCHAR(20) NOT NULL,
    cambiado_por    VARCHAR(20) NOT NULL CHECK (cambiado_por IN ('agent','admin')),
    nota            TEXT,                    -- Optional context from the admin
    created_at      TIMESTAMP   NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_order_status_log_order_id ON order_status_log (order_id);


-- ── stock_alerts ──────────────────────────────────────────────────────────────
-- Records every stock event: when a material reaches zero ('agotado') or drops
-- below the configured LOW_STOCK_THRESHOLD ('bajo'). The notification service
-- reads rows where notificado = FALSE, sends the Telegram alert, then sets
-- notificado = TRUE. This prevents duplicate notifications on restarts.
CREATE TABLE IF NOT EXISTS stock_alerts (
    id               UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    material_id      UUID        NOT NULL REFERENCES materials (id),
    stock_al_momento INTEGER     NOT NULL,   -- Stock level at the time of the event
    tipo             VARCHAR(10) NOT NULL CHECK (tipo IN ('agotado','bajo')),
    notificado       BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMP   NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_stock_alerts_material_id  ON stock_alerts (material_id);
CREATE INDEX IF NOT EXISTS idx_stock_alerts_notificado   ON stock_alerts (notificado); -- for polling unsent alerts
