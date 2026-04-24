"""Pydantic models for MQTT command and status payloads."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


# ── Commands (incoming) ──────────────────────────────────────────────────────

class MappingStartCmd(BaseModel):
    """Payload for robot/{id}/cmd/mapping/start."""
    pass


class MappingEndCmd(BaseModel):
    """Payload for robot/{id}/cmd/mapping/end."""
    pass


class MappingGenerateCmd(BaseModel):
    """Payload for robot/{id}/cmd/mapping/generate."""
    session_id: str | None = None


class MappingAbortCmd(BaseModel):
    """Payload for robot/{id}/cmd/mapping/abort."""
    pass


class MissionLaunchCmd(BaseModel):
    """Payload for robot/{id}/cmd/mission/launch."""
    mission_id: str


class MissionAbortCmd(BaseModel):
    """Payload for robot/{id}/cmd/mission/abort."""
    pass


class EStopCmd(BaseModel):
    """Payload for robot/{id}/cmd/system/estop."""
    pass


# ── Status (outgoing) ───────────────────────────────────────────────────────

class TreeStatus(BaseModel):
    """Payload for robot/{id}/status/tree."""
    state: str
    active_node: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MappingStatus(BaseModel):
    """Payload for robot/{id}/status/mapping."""
    status: str  # recording | generating | completed | failed
    session_id: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MissionStatus(BaseModel):
    """Payload for robot/{id}/status/mission."""
    mission_id: str
    status: str  # active | completed | failed | aborted
    waypoint_index: int = 0
    total_waypoints: int = 0
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class WaypointStatus(BaseModel):
    """Payload for robot/{id}/status/waypoint."""
    mission_id: str
    waypoint_index: int
    waypoint_id: str | None = None
    label: str | None = None
    waypoint_type: str = "terrain"  # asset | terrain
    inspection: str | None = None
    status: str  # navigating | reached | failed
    gait: int = 1
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ErrorStatus(BaseModel):
    """Payload for robot/{id}/status/error."""
    source: str
    message: str
    recoverable: bool = True
    details: dict[str, Any] | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
