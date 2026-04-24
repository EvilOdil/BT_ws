"""Database query helpers for missions, waypoints, and event logging."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from robot_bt.db.models import EventLog, MappingSession, Mission, Waypoint

logger = logging.getLogger(__name__)


def get_mission_waypoints(session: Session, mission_id: str) -> list[dict]:
    """Fetch ordered waypoints for a mission, returned as dicts for the blackboard.

    Waypoints contain only x, y, z positions (no orientation) and map to ROS2
    geometry_msgs/msg/PointStamped published to /goal_point topic.
    """
    mission = session.get(Mission, mission_id)
    if mission is None:
        logger.error("Mission %s not found", mission_id)
        return []

    waypoints = (
        session.query(Waypoint)
        .filter(Waypoint.mission_id == mission_id)
        .order_by(Waypoint.sequence_order)
        .all()
    )

    return [
        {
            "id": wp.id,
            "index": wp.sequence_order,
            "label": wp.label,
            "frame_id": wp.frame_id,
            "x": wp.pos_x,
            "y": wp.pos_y,
            "z": wp.pos_z,
            "gait": wp.gait,
            "type": wp.waypoint_type,
            "inspection": wp.inspection,
        }
        for wp in waypoints
    ]


def update_mission_status(session: Session, mission_id: str, status: str) -> None:
    """Update a mission's status."""
    mission = session.get(Mission, mission_id)
    if mission:
        mission.status = status
        mission.updated_at = datetime.now(timezone.utc)
        session.commit()


def log_event(
    session: Session,
    *,
    source: str,
    event_type: str,
    status: str | None = None,
    node_name: str | None = None,
    mission_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> EventLog:
    """Insert an event log row. Returns the created EventLog for MQTT forwarding."""
    event = EventLog(
        source=source,
        event_type=event_type,
        status=status,
        node_name=node_name,
        mission_id=mission_id,
        payload=payload,
        timestamp=datetime.now(timezone.utc),
    )
    try:
        session.add(event)
        session.commit()
    except Exception:
        logger.exception("Failed to log event to database, rolling back")
        session.rollback()
    return event


def create_mapping_session(session: Session) -> MappingSession:
    """Create a new mapping session record."""
    ms = MappingSession(
        status="recording",
        started_at=datetime.now(timezone.utc),
    )
    session.add(ms)
    session.commit()
    return ms


def update_mapping_session(
    session: Session,
    session_id: str,
    *,
    status: str | None = None,
    rosbag_path: str | None = None,
    map_path: str | None = None,
) -> None:
    """Update a mapping session's fields."""
    ms = session.get(MappingSession, uuid.UUID(session_id))
    if ms is None:
        return
    if status:
        ms.status = status
    if rosbag_path:
        ms.rosbag_path = rosbag_path
    if map_path:
        ms.map_path = map_path
    if status in ("completed", "failed", "recorded"):
        ms.ended_at = datetime.now(timezone.utc)
    session.commit()
