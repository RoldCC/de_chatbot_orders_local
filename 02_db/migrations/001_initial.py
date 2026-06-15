"""001_initial — Full initial schema migration.

This migration creates the complete database schema from scratch.
It mirrors schema.sql exactly — the two must be kept in sync.

schema.sql is used by Docker for fresh container initialization.
This Alembic migration is used when applying schema changes to an
existing database (e.g. staging or production without wiping data).

Revision ID: 001
Create Date: 2026-Jun-14
"""

from alembic import op
import sqlalchemy as sa

# ── Alembic metadata ──────────────────────────────────────────────────────────
revision = "001"
down_revision = None   # First migration — no parent
branch_labels = None
depends_on = None


def upgrade() -> None:
    # pgcrypto provides gen_random_uuid() used as PK default on every table.
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')

    # ── customers ─────────────────────────────────────────────────────────────
    # All PII fields use LargeBinary (maps to BYTEA in PostgreSQL) to store
    # AES-256-GCM ciphertext. Never use String/Text for encrypted binary data.
    op.create_table(
        "customers",
        sa.Column("id",               sa.UUID(),        primary_key=True,  server_default=sa.text("gen_random_uuid()")),
        sa.Column("telegram_id_hash", sa.String(64),    nullable=False,    unique=True),
        sa.Column("nombre_enc",       sa.LargeBinary(), nullable=True),
        sa.Column("email_enc",        sa.LargeBinary(), nullable=True),
        sa.Column("telefono_enc",     sa.LargeBinary(), nullable=True),
        sa.Column("direccion_enc",    sa.LargeBinary(), nullable=True),
        sa.Column("consent",          sa.Boolean(),     nullable=False,    server_default="FALSE"),
        sa.Column("consent_at",       sa.TIMESTAMP(),   nullable=True),
        sa.Column("deleted_at",       sa.TIMESTAMP(),   nullable=True),   # soft delete
        sa.Column("created_at",       sa.TIMESTAMP(),   nullable=False,    server_default=sa.text("NOW()")),
    )
    # Index for the hot-path query: look up a customer by their hashed Telegram ID
    # on every incoming message.
    op.create_index("idx_customers_telegram_id_hash", "customers", ["telegram_id_hash"])

    # ── materials ─────────────────────────────────────────────────────────────
    # stock_unidades has a CHECK constraint at the DB level as a final safety net,
    # even though the application enforces it inside the SELECT FOR UPDATE transaction.
    op.create_table(
        "materials",
        sa.Column("id",               sa.UUID(),          primary_key=True,  server_default=sa.text("gen_random_uuid()")),
        sa.Column("nombre",           sa.String(100),     nullable=False),
        sa.Column("color",            sa.String(50),      nullable=False),
        sa.Column("acabado",          sa.String(50),      nullable=True),
        sa.Column("stock_unidades",   sa.Integer(),       nullable=False,    server_default="0"),
        sa.Column("precio_por_gramo", sa.Numeric(10, 4),  nullable=False),
        sa.Column("descripcion",      sa.String(500),     nullable=True),
        sa.Column("activo",           sa.Boolean(),       nullable=False,    server_default="TRUE"),
        sa.Column("updated_at",       sa.TIMESTAMP(),     nullable=False,    server_default=sa.text("NOW()")),
        sa.CheckConstraint("stock_unidades >= 0", name="ck_materials_stock_non_negative"),
    )

    # ── conversations ─────────────────────────────────────────────────────────
    # Pointer table: links a customer to their Redis key. Message content lives
    # only in Redis (TTL 24h). This table is for audit and admin visibility.
    op.create_table(
        "conversations",
        sa.Column("id",          sa.UUID(),       primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("customer_id", sa.UUID(),       nullable=False),
        sa.Column("redis_key",   sa.String(200),  nullable=False),
        sa.Column("status",      sa.String(20),   nullable=False, server_default="'active'"),
        sa.Column("started_at",  sa.TIMESTAMP(),  nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at",  sa.TIMESTAMP(),  nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
    )
    op.create_index("idx_conversations_customer_id", "conversations", ["customer_id"])

    # ── orders ────────────────────────────────────────────────────────────────
    # Full print job specification. Created inside an ACID transaction that also
    # decrements materials.stock_unidades under SELECT FOR UPDATE lock.
    op.create_table(
        "orders",
        sa.Column("id",              sa.UUID(),         primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("customer_id",     sa.UUID(),         nullable=False),
        sa.Column("conversation_id", sa.UUID(),         nullable=True),
        sa.Column("material_id",     sa.UUID(),         nullable=False),
        sa.Column("reference",       sa.String(20),     nullable=False, unique=True),
        sa.Column("alto_cm",         sa.Numeric(8, 2),  nullable=False),
        sa.Column("ancho_cm",        sa.Numeric(8, 2),  nullable=False),
        sa.Column("largo_cm",        sa.Numeric(8, 2),  nullable=False),
        sa.Column("cantidad",        sa.Integer(),      nullable=False, server_default="1"),
        sa.Column("infill_pct",      sa.Integer(),      nullable=False),
        sa.Column("acabado",         sa.String(50),     nullable=True),
        sa.Column("peso_gramos",     sa.Numeric(10, 2), nullable=True),
        sa.Column("precio_total",    sa.Numeric(10, 2), nullable=True),
        sa.Column("status",          sa.String(20),     nullable=False, server_default="'pending'"),
        sa.Column("estimated_at",    sa.TIMESTAMP(),    nullable=True),
        sa.Column("delivered_at",    sa.TIMESTAMP(),    nullable=True),
        sa.Column("created_at",      sa.TIMESTAMP(),    nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["customer_id"],     ["customers.id"]),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"]),
        sa.ForeignKeyConstraint(["material_id"],     ["materials.id"]),
        sa.CheckConstraint("cantidad > 0",                              name="ck_orders_cantidad_positive"),
        sa.CheckConstraint("infill_pct BETWEEN 1 AND 100",             name="ck_orders_infill_range"),
        sa.CheckConstraint(
            "status IN ('pending','confirmed','printing','ready','delivered','cancelled','on_hold')",
            name="ck_orders_status_valid",
        ),
    )
    op.create_index("idx_orders_customer_id",  "orders", ["customer_id"])
    op.create_index("idx_orders_material_id",  "orders", ["material_id"])
    op.create_index("idx_orders_status",       "orders", ["status"])
    op.create_index("idx_orders_reference",    "orders", ["reference"])

    # ── order_status_log ──────────────────────────────────────────────────────
    # Immutable audit trail. Every call to update_order_status() in services/orders.py
    # must insert a row here — never update orders.status without a corresponding log entry.
    op.create_table(
        "order_status_log",
        sa.Column("id",              sa.UUID(),      primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("order_id",        sa.UUID(),      nullable=False),
        sa.Column("status_anterior", sa.String(20),  nullable=True),   # NULL for the initial 'pending' entry
        sa.Column("status_nuevo",    sa.String(20),  nullable=False),
        sa.Column("cambiado_por",    sa.String(20),  nullable=False),
        sa.Column("nota",            sa.Text(),      nullable=True),
        sa.Column("created_at",      sa.TIMESTAMP(), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"]),
        sa.CheckConstraint("cambiado_por IN ('agent','admin')", name="ck_order_status_log_actor"),
    )
    op.create_index("idx_order_status_log_order_id", "order_status_log", ["order_id"])

    # ── stock_alerts ──────────────────────────────────────────────────────────
    # Written whenever stock drops to zero ('agotado') or below threshold ('bajo').
    # The notificado flag is used to prevent re-sending alerts on service restarts.
    op.create_table(
        "stock_alerts",
        sa.Column("id",               sa.UUID(),      primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("material_id",      sa.UUID(),      nullable=False),
        sa.Column("stock_al_momento", sa.Integer(),   nullable=False),
        sa.Column("tipo",             sa.String(10),  nullable=False),
        sa.Column("notificado",       sa.Boolean(),   nullable=False, server_default="FALSE"),
        sa.Column("created_at",       sa.TIMESTAMP(), nullable=False, server_default=sa.text("NOW()")),
        sa.ForeignKeyConstraint(["material_id"], ["materials.id"]),
        sa.CheckConstraint("tipo IN ('agotado','bajo')", name="ck_stock_alerts_tipo"),
    )
    op.create_index("idx_stock_alerts_material_id", "stock_alerts", ["material_id"])
    op.create_index("idx_stock_alerts_notificado",  "stock_alerts", ["notificado"])


def downgrade() -> None:
    # Tables must be dropped in reverse dependency order to avoid FK constraint errors.
    op.drop_table("stock_alerts")
    op.drop_table("order_status_log")
    op.drop_table("orders")
    op.drop_table("conversations")
    op.drop_table("materials")
    op.drop_table("customers")
