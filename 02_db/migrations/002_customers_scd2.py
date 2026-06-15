"""002_customers_scd2 — Add SCD Type 2 columns to customers.

Adds valid_from, valid_to, is_current, version to track the full history of
customer PII changes without losing old data.

When a customer updates their details, the current row is closed
(valid_to = NOW(), is_current = FALSE) and a new row is inserted with
version + 1. Orders and conversations retain their FK to the original
version row — no orphaned records.

Existing rows are backfilled as version 1, is_current = TRUE,
valid_from = their original created_at.

Revision ID: 002
Down revision: 001
Create Date: 2026-Jun-15
"""

from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("customers", sa.Column("valid_from",  sa.TIMESTAMP(), nullable=False, server_default=sa.text("NOW()")))
    op.add_column("customers", sa.Column("valid_to",    sa.TIMESTAMP(), nullable=True))
    op.add_column("customers", sa.Column("is_current",  sa.Boolean(),   nullable=False, server_default="TRUE"))
    op.add_column("customers", sa.Column("version",     sa.Integer(),   nullable=False, server_default="1"))

    # Backfill: existing rows should reflect their actual creation time,
    # not the migration timestamp that server_default produced.
    op.execute("UPDATE customers SET valid_from = created_at")

    # Partial unique index: only one is_current = TRUE row per telegram_id_hash.
    # postgresql_where limits the uniqueness constraint to current rows only —
    # historical rows (is_current = FALSE) can share the same telegram_id_hash.
    op.create_index(
        "idx_customers_current",
        "customers",
        ["telegram_id_hash"],
        unique=True,
        postgresql_where=sa.text("is_current = TRUE"),
    )


def downgrade() -> None:
    op.drop_index("idx_customers_current", table_name="customers")
    op.drop_column("customers", "version")
    op.drop_column("customers", "is_current")
    op.drop_column("customers", "valid_to")
    op.drop_column("customers", "valid_from")
