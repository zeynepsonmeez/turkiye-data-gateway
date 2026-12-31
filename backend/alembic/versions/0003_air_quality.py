"""Create air_stations and air_readings tables

Revision ID: 0003
Revises: 0002
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "air_stations",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("source_station_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("address", sa.String(200)),
        sa.Column("latitude", sa.Float, nullable=False),
        sa.Column("longitude", sa.Float, nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("source", "source_station_id", name="uq_air_stations_source_station"),
        sa.CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_air_stations_latitude"),
        sa.CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_air_stations_longitude"),
    )
    op.execute(
        "ALTER TABLE air_stations ADD COLUMN geom geography(Point, 4326) "
        "GENERATED ALWAYS AS "
        "(ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography) STORED"
    )
    op.execute("CREATE INDEX ix_air_stations_geom ON air_stations USING GIST (geom)")

    op.create_table(
        "air_readings",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "station_id",
            sa.BigInteger,
            sa.ForeignKey("air_stations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False),
        *(sa.Column(name, sa.Float) for name in ("pm10", "so2", "o3", "no2", "co", "aqi")),
        sa.Column("dominant_pollutant", sa.String(8)),
        *_timestamps(),
        sa.UniqueConstraint("station_id", "measured_at", name="uq_air_readings_station_time"),
    )
    op.create_index(
        "ix_air_readings_station_time",
        "air_readings",
        ["station_id", sa.text("measured_at DESC")],
    )


def downgrade() -> None:
    op.drop_table("air_readings")
    op.drop_table("air_stations")
