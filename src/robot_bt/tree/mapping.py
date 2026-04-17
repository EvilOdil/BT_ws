"""Mapping subtree behaviour nodes.

Sequence:
  1. CheckMappingRequested (guard)
  2. StartDlioSlam
  3. StartRosbagRecording
  4. ReportStatus("recording")
  5. WaitForMappingEnd
  6. StopRosbagRecording
  7. WaitForGenerateMap
  8. TriggerMapGeneration
  9. StopDlioSlam
  10. ResetMappingFlags
"""

from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import py_trees

from robot_bt.comms.mqtt_client import MQTTClient
from robot_bt.comms.ros2_bridge import ROS2Bridge
from robot_bt.db.queries import (
    create_mapping_session,
    log_event,
    update_mapping_session,
)
from robot_bt.tree.common import ReportStatus, ResetBlackboardKeys
from robot_bt.tree.guards import CheckBlackboardFlag, WaitForBlackboardFlag

logger = logging.getLogger(__name__)

# Shared executor for offloading blocking Zenoh calls
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="bt-mapping")


class StartDlioSlam(py_trees.behaviour.Behaviour):
    """Start DLIO SLAM via Zenoh service call."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future: Future | None = None

    def initialise(self) -> None:
        self._future = _executor.submit(self._bridge.start_dlio_slam)

    def update(self) -> py_trees.common.Status:
        if self._future is None:
            return py_trees.common.Status.FAILURE
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        try:
            result = self._future.result()
        except Exception as e:
            logger.error("DLIO start failed: %s", e)
            return py_trees.common.Status.FAILURE
        if result:
            session = self._db_factory()
            log_event(session, source="bt_node", event_type="dlio_started", status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        return py_trees.common.Status.FAILURE

    def terminate(self, new_status: py_trees.common.Status) -> None:
        if new_status == py_trees.common.Status.INVALID and self._future and not self._future.done():
            self._future.cancel()


class StartRosbagRecording(py_trees.behaviour.Behaviour):
    """Start rosbag recording via Zenoh action goal."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future: Future | None = None

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mapping/session_id", access=py_trees.common.Access.WRITE)

    def initialise(self) -> None:
        self._future = _executor.submit(self._bridge.start_rosbag_recording)

    def update(self) -> py_trees.common.Status:
        if self._future is None:
            return py_trees.common.Status.FAILURE
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        try:
            result = self._future.result()
        except Exception as e:
            logger.error("Rosbag recording start failed: %s", e)
            return py_trees.common.Status.FAILURE
        if result:
            # Create a mapping session in DB
            session = self._db_factory()
            ms = create_mapping_session(session)
            self.bb.set("mapping/session_id", str(ms.id))
            log_event(session, source="bt_node", event_type="rosbag_started", status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        return py_trees.common.Status.FAILURE

    def terminate(self, new_status: py_trees.common.Status) -> None:
        if new_status == py_trees.common.Status.INVALID and self._future and not self._future.done():
            self._future.cancel()


class StopRosbagRecording(py_trees.behaviour.Behaviour):
    """Stop rosbag recording and save."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future: Future | None = None

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mapping/session_id", access=py_trees.common.Access.READ)

    def initialise(self) -> None:
        self._future = _executor.submit(self._bridge.stop_rosbag_recording)

    def update(self) -> py_trees.common.Status:
        if self._future is None:
            return py_trees.common.Status.FAILURE
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        try:
            result = self._future.result()
        except Exception as e:
            logger.error("Rosbag stop failed: %s", e)
            return py_trees.common.Status.FAILURE
        if result:
            session = self._db_factory()
            try:
                sid = self.bb.get("mapping/session_id")
                update_mapping_session(session, sid, status="recorded")
            except KeyError:
                pass
            log_event(session, source="bt_node", event_type="rosbag_stopped", status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        return py_trees.common.Status.FAILURE

    def terminate(self, new_status: py_trees.common.Status) -> None:
        if new_status == py_trees.common.Status.INVALID and self._future and not self._future.done():
            self._future.cancel()


class TriggerMapGeneration(py_trees.behaviour.Behaviour):
    """Trigger map generation action server."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future: Future | None = None

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mapping/session_id", access=py_trees.common.Access.READ)

    def initialise(self) -> None:
        self._future = _executor.submit(self._bridge.trigger_map_generation, "")

    def update(self) -> py_trees.common.Status:
        if self._future is None:
            return py_trees.common.Status.FAILURE
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        try:
            result = self._future.result()
        except Exception as e:
            logger.error("Map generation failed: %s", e)
            return py_trees.common.Status.FAILURE
        if result and result.get("success"):
            session = self._db_factory()
            try:
                sid = self.bb.get("mapping/session_id")
                update_mapping_session(
                    session, sid, status="completed", map_path=result.get("map_path", "")
                )
            except KeyError:
                pass
            log_event(
                session, source="bt_node", event_type="map_generated",
                status="success", node_name=self.name,
                payload={"map_path": result.get("map_path", "")},
            )
            session.close()
            return py_trees.common.Status.SUCCESS
        return py_trees.common.Status.FAILURE

    def terminate(self, new_status: py_trees.common.Status) -> None:
        if new_status == py_trees.common.Status.INVALID and self._future and not self._future.done():
            self._future.cancel()


class StopDlioSlam(py_trees.behaviour.Behaviour):
    """Stop DLIO SLAM service."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future: Future | None = None

    def initialise(self) -> None:
        self._future = _executor.submit(self._bridge.stop_dlio_slam)

    def update(self) -> py_trees.common.Status:
        if self._future is None:
            return py_trees.common.Status.FAILURE
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        try:
            result = self._future.result()
        except Exception as e:
            logger.error("DLIO stop failed: %s", e)
            return py_trees.common.Status.FAILURE
        if result:
            session = self._db_factory()
            log_event(session, source="bt_node", event_type="dlio_stopped", status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        return py_trees.common.Status.FAILURE

    def terminate(self, new_status: py_trees.common.Status) -> None:
        if new_status == py_trees.common.Status.INVALID and self._future and not self._future.done():
            self._future.cancel()


def create_mapping_subtree(
    ros2_bridge: ROS2Bridge,
    mqtt_client: MQTTClient,
    db_session_factory: Any,
) -> py_trees.composites.Sequence:
    """Build the complete mapping subtree."""
    seq = py_trees.composites.Sequence("Mapping", memory=True)

    seq.add_children(
        [
            CheckBlackboardFlag("CheckMappingRequested", "mapping/requested"),
            StartDlioSlam("StartDLIO", ros2_bridge, db_session_factory),
            StartRosbagRecording("StartRosbag", ros2_bridge, db_session_factory),
            ReportStatus(
                "ReportRecording",
                mqtt_client,
                "mapping",
                {"status": "recording"},
                db_session_factory,
            ),
            WaitForBlackboardFlag("WaitForMappingEnd", "mapping/end_requested"),
            StopRosbagRecording("StopRosbag", ros2_bridge, db_session_factory),
            WaitForBlackboardFlag("WaitForGenerateMap", "mapping/generate_requested"),
            TriggerMapGeneration("GenerateMap", ros2_bridge, db_session_factory),
            StopDlioSlam("StopDLIO", ros2_bridge, db_session_factory),
            ReportStatus(
                "ReportMappingComplete",
                mqtt_client,
                "mapping",
                {"status": "completed"},
                db_session_factory,
            ),
            ResetBlackboardKeys(
                "ResetMappingFlags",
                {
                    "mapping/requested": False,
                    "mapping/end_requested": False,
                    "mapping/generate_requested": False,
                    "mapping/session_id": None,
                },
            ),
        ]
    )

    return seq
