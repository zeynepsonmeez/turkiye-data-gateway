from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Quake(Base):
    """One earthquake as reported by one source.

    The PostGIS `geom` column is generated from latitude/longitude in the migration and is
    not mapped here; spatial queries reference it directly.
    """

    __tablename__ = "quakes"
    __table_args__ = (UniqueConstraint("source", "source_event_id", name="uq_quakes_source_event"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    source_event_id: Mapped[str] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    magnitude: Mapped[float] = mapped_column(Float)
    magnitude_type: Mapped[str] = mapped_column(String(8))
    depth_km: Mapped[float] = mapped_column(Float)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    location: Mapped[str] = mapped_column(String(200))
    province: Mapped[str | None] = mapped_column(String(64))
    district: Mapped[str | None] = mapped_column(String(64))
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SourceStatus(Base):
    """Health of one upstream source, including its circuit breaker state."""

    __tablename__ = "source_status"

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    circuit_open_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_record_count: Mapped[int | None] = mapped_column(Integer)


class FxRate(Base):
    """One currency in one TCMB daily bulletin. Rates are TRY per `unit` of the currency."""

    __tablename__ = "fx_rates"
    __table_args__ = (
        UniqueConstraint("source", "bulletin_date", "currency_code", name="uq_fx_rates_bulletin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    bulletin_date: Mapped[date] = mapped_column(Date)
    bulletin_no: Mapped[str | None] = mapped_column(String(16))
    currency_code: Mapped[str] = mapped_column(String(3))
    name_tr: Mapped[str] = mapped_column(String(64))
    name_en: Mapped[str] = mapped_column(String(64))
    unit: Mapped[int] = mapped_column(Integer)
    forex_buying: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    forex_selling: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    banknote_buying: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    banknote_selling: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AirStation(Base):
    """An air quality monitoring station. `geom` is generated in the migration, as for quakes."""

    __tablename__ = "air_stations"
    __table_args__ = (
        UniqueConstraint("source", "source_station_id", name="uq_air_stations_source_station"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    source_station_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(100))
    address: Mapped[str | None] = mapped_column(String(200))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AirReading(Base):
    """Hourly pollutant concentrations (µg/m³; CO in µg/m³ as published) and the AQI."""

    __tablename__ = "air_readings"
    __table_args__ = (
        UniqueConstraint("station_id", "measured_at", name="uq_air_readings_station_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    station_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("air_stations.id", ondelete="CASCADE")
    )
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    pm10: Mapped[float | None] = mapped_column(Float)
    so2: Mapped[float | None] = mapped_column(Float)
    o3: Mapped[float | None] = mapped_column(Float)
    no2: Mapped[float | None] = mapped_column(Float)
    co: Mapped[float | None] = mapped_column(Float)
    aqi: Mapped[float | None] = mapped_column(Float)
    dominant_pollutant: Mapped[str | None] = mapped_column(String(8))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
