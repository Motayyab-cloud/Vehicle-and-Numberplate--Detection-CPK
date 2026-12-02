"""ORM tables. The schema itself is created by Alembic (migrations/versions/001_initial.py);
keep both in sync."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (BigInteger, DateTime, Float, ForeignKey, Index, Integer, Text,
                        UniqueConstraint)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    camera_id: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text)        # streamer|rtsp|webcam|upload|demo|photo
    source_ref: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(Text)
    device: Mapped[str] = mapped_column(Text)
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)

    sightings: Mapped[list["Sighting"]] = relationship(back_populates="run",
                                                       passive_deletes=True)


class Sighting(Base):
    __tablename__ = "sightings"
    __table_args__ = (
        UniqueConstraint("run_id", "track_id", name="uq_sightings_run_track"),
        Index("ix_sightings_last_seen", "last_seen"),
        Index("ix_sightings_vehicle_type", "vehicle_type"),
        Index("ix_sightings_color", "color"),
        Index("ix_sightings_plate_fuzzy_trgm", "plate_fuzzy", postgresql_using="gin",
              postgresql_ops={"plate_fuzzy": "gin_trgm_ops"}),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"))
    track_id: Mapped[int] = mapped_column(Integer)
    vehicle_type: Mapped[str] = mapped_column(Text)
    det_conf: Mapped[float] = mapped_column(Float(24))
    plate_text: Mapped[str | None] = mapped_column(Text)
    plate_norm: Mapped[str | None] = mapped_column(Text)
    plate_fuzzy: Mapped[str | None] = mapped_column(Text)
    plate_conf: Mapped[float | None] = mapped_column(Float(24))
    color: Mapped[str | None] = mapped_column(Text)
    color_conf: Mapped[float | None] = mapped_column(Float(24))
    shape: Mapped[str | None] = mapped_column(Text)
    crop_path: Mapped[str | None] = mapped_column(Text)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    run: Mapped[Run] = relationship(back_populates="sightings")
