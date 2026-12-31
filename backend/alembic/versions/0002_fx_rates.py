"""Create fx_rates table

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    rate = sa.Numeric(18, 6)
    op.create_table(
        "fx_rates",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("bulletin_date", sa.Date, nullable=False),
        sa.Column("bulletin_no", sa.String(16)),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.Column("name_tr", sa.String(64), nullable=False),
        sa.Column("name_en", sa.String(64), nullable=False),
        sa.Column("unit", sa.Integer, nullable=False),
        sa.Column("forex_buying", rate),
        sa.Column("forex_selling", rate),
        sa.Column("banknote_buying", rate),
        sa.Column("banknote_selling", rate),
        sa.Column(
            "ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "source", "bulletin_date", "currency_code", name="uq_fx_rates_bulletin"
        ),
        sa.CheckConstraint("unit > 0", name="ck_fx_rates_unit"),
        sa.CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="ck_fx_rates_code"),
    )
    op.create_index(
        "ix_fx_rates_currency_date", "fx_rates", ["currency_code", sa.text("bulletin_date DESC")]
    )
    op.create_index("ix_fx_rates_date", "fx_rates", [sa.text("bulletin_date DESC")])


def downgrade() -> None:
    op.drop_table("fx_rates")
