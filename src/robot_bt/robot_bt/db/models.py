"""SQLAlchemy ORM models for missions, waypoints, event logs, and mapping sessions."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Mission(Base):
    __tablename__ = "missions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    location: Mapped[str] = mapped_column(String(32))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="created")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    waypoints: Mapped[list[Waypoint]] = relationship(
        back_populates="mission", order_by="Waypoint.sequence_order", cascade="all, delete-orphan"
    )


class Waypoint(Base):
    __tablename__ = "waypoints"
    __table_args__ = (
        UniqueConstraint("mission_id", "sequence_order"),
        CheckConstraint("gait BETWEEN 1 AND 4", name="valid_gait"),
        CheckConstraint("waypoint_type IN ('asset', 'terrain')", name="valid_waypoint_type"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    mission_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("missions.id", ondelete="CASCADE")
    )
    sequence_order: Mapped[int] = mapped_column(Integer)
    label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pos_x: Mapped[float] = mapped_column(Double)
    pos_y: Mapped[float] = mapped_column(Double)
    pos_z: Mapped[float] = mapped_column(Double, default=0.0)
    gait: Mapped[int] = mapped_column(Integer, default=1)
    waypoint_type: Mapped[str] = mapped_column(String(16), default="terrain")
    inspection: Mapped[str | None] = mapped_column(String(128), nullable=True)
    frame_id: Mapped[str] = mapped_column(String(64), default="map")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    mission: Mapped[Mission] = relationship(back_populates="waypoints")


class EventLog(Base):
    __tablename__ = "event_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    mission_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("missions.id"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(64))
    node_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class MappingSession(Base):
    __tablename__ = "mapping_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    rosbag_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    map_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="idle")
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
