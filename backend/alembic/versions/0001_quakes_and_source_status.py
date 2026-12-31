"""Create quakes and source_status tables

Revision ID: 0001
Revises:
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "quakes",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("source_event_id", sa.String(64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("magnitude", sa.Float, nullable=False),
        sa.Column("magnitude_type", sa.String(8), nullable=False),
        sa.Column("depth_km", sa.Float, nullable=False),
        sa.Column("latitude", sa.Float, nullable=False),
        sa.Column("longitude", sa.Float, nullable=False),
        sa.Column("location", sa.String(200), nullable=False),
        sa.Column("province", sa.String(64)),
        sa.Column("district", sa.String(64)),
        sa.Column("source_updated_at", sa.DateTime(timezone=True)),
        sa.Column(
            "ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source", "source_event_id", name="uq_quakes_source_event"),
        sa.CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_quakes_latitude"),
        sa.CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_quakes_longitude"),
    )
    op.execute(
        "ALTER TABLE quakes ADD COLUMN geom geography(Point, 4326) "
        "GENERATED ALWAYS AS "
        "(ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography) STORED"
    )
    op.create_index("ix_quakes_occurred_at", "quakes", [sa.text("occurred_at DESC")])
    op.create_index("ix_quakes_magnitude", "quakes", ["magnitude"])
    op.execute("CREATE INDEX ix_quakes_geom ON quakes USING GIST (geom)")

    op.create_table(
        "source_status",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text),
        sa.Column("consecutive_failures", sa.Integer, nullable=False, server_default="0"),
        sa.Column("circuit_open_until", sa.DateTime(timezone=True)),
        sa.Column("last_record_count", sa.Integer),
    )


def downgrade() -> None:
    op.drop_table("source_status")
    op.drop_table("quakes")
