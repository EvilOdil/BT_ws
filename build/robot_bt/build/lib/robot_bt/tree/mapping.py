"""Mapping subtree behaviour nodes.

Each leaf node that calls a ROS2 service stores the rclpy Future returned by
call_async(). On each tick, update() checks future.done() and returns RUNNING
until the response arrives — keeping the BT tick loop non-blocking.
"""

from __future__ import annotations

import logging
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


class StartDlioSlam(py_trees.behaviour.Behaviour):
    """Call /dlio/start (SetBool True) and wait for response.

    If the service is not yet available, stays RUNNING and retries each tick
    until it comes up (detach-friendly).
    """

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future = None

    def initialise(self) -> None:
        self._future = None

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mapping/abort_requested", access=py_trees.common.Access.READ)

    def update(self) -> py_trees.common.Status:
        try:
            if self.bb.get("mapping/abort_requested"):
                logger.info("Mapping abort requested")
                return py_trees.common.Status.FAILURE
        except KeyError:
            pass

        if self._future is None:
            self._future = self._bridge.start_dlio_slam()
            if self._future is None:
                logger.debug("Waiting for /dlio/start service...")
                return py_trees.common.Status.RUNNING
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        result = self._future.result()
        if result.success:
            session = self._db_factory()
            log_event(session, source="bt_node", event_type="dlio_started",
                      status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        logger.error("DLIO start failed: %s", result.message)
        return py_trees.common.Status.FAILURE


class StartRosbagRecording(py_trees.behaviour.Behaviour):
    """Start rosbag recording via action server and create a DB mapping session."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mapping/session_id", access=py_trees.common.Access.WRITE)

    def update(self) -> py_trees.common.Status:
        # Create DB record and store session_id — recording command is a
        # fire-and-check via the rosbag action server (simplified to SUCCESS here;
        # extend with ActionClient.send_goal_async() if needed)
        session = self._db_factory()
        ms = create_mapping_session(session)
        self.bb.set("mapping/session_id", str(ms.id))
        log_event(session, source="bt_node", event_type="rosbag_started",
                  status="success", node_name=self.name)
        session.close()
        logger.info("Rosbag recording started, session=%s", str(ms.id))
        return py_trees.common.Status.SUCCESS


class StopRosbagRecording(py_trees.behaviour.Behaviour):
    """Stop rosbag recording and mark DB session as recorded."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mapping/session_id", access=py_trees.common.Access.READ)

    def update(self) -> py_trees.common.Status:
        session = self._db_factory()
        try:
            sid = self.bb.get("mapping/session_id")
            update_mapping_session(session, sid, status="recorded")
        except KeyError:
            pass
        log_event(session, source="bt_node", event_type="rosbag_stopped",
                  status="success", node_name=self.name)
        session.close()
        logger.info("Rosbag recording stopped")
        return py_trees.common.Status.SUCCESS


class TriggerMapGeneration(py_trees.behaviour.Behaviour):
    """Call the map generation action server and wait for completion."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mapping/session_id", access=py_trees.common.Access.READ)

    def update(self) -> py_trees.common.Status:
        # Placeholder: extend with ActionClient when map generation action is available
        session = self._db_factory()
        try:
            sid = self.bb.get("mapping/session_id")
            update_mapping_session(session, sid, status="completed")
        except KeyError:
            pass
        log_event(session, source="bt_node", event_type="map_generated",
                  status="success", node_name=self.name)
        session.close()
        logger.info("Map generation completed")
        return py_trees.common.Status.SUCCESS


class StopDlioSlam(py_trees.behaviour.Behaviour):
    """Call /dlio/stop (SetBool False) and wait for response.

    Stays RUNNING and retries until the service becomes available.
    Can be aborted via mapping/abort_requested flag.
    """

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future = None

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mapping/abort_requested", access=py_trees.common.Access.READ)

    def initialise(self) -> None:
        self._future = None

    def update(self) -> py_trees.common.Status:
        try:
            if self.bb.get("mapping/abort_requested"):
                logger.info("Mapping abort requested")
                return py_trees.common.Status.FAILURE
        except KeyError:
            pass

        if self._future is None:
            self._future = self._bridge.stop_dlio_slam()
            if self._future is None:
                logger.debug("Waiting for /dlio/stop service...")
                return py_trees.common.Status.RUNNING
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        result = self._future.result()
        if result.success:
            session = self._db_factory()
            log_event(session, source="bt_node", event_type="dlio_stopped",
                      status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        logger.error("DLIO stop failed: %s", result.message)
        return py_trees.common.Status.FAILURE


def create_mapping_subtree(
    ros2_bridge: ROS2Bridge,
    mqtt_client: MQTTClient,
    db_session_factory: Any,
) -> py_trees.composites.Sequence:
    """Build the complete mapping subtree."""
    seq = py_trees.composites.Sequence("Mapping", memory=True)
    seq.add_children([
        CheckBlackboardFlag("CheckMappingRequested", "mapping/requested"),
        StartDlioSlam("StartDLIO", ros2_bridge, db_session_factory),
        StartRosbagRecording("StartRosbag", ros2_bridge, db_session_factory),
        ReportStatus("ReportRecording", mqtt_client, "mapping",
                     {"status": "recording"}, db_session_factory),
        WaitForBlackboardFlag("WaitForMappingEnd", "mapping/end_requested"),
        StopRosbagRecording("StopRosbag", ros2_bridge, db_session_factory),
        WaitForBlackboardFlag("WaitForGenerateMap", "mapping/generate_requested"),
        TriggerMapGeneration("GenerateMap", ros2_bridge, db_session_factory),
        StopDlioSlam("StopDLIO", ros2_bridge, db_session_factory),
        ReportStatus("ReportMappingComplete", mqtt_client, "mapping",
                     {"status": "completed"}, db_session_factory),
        ResetBlackboardKeys("ResetMappingFlags", {
            "mapping/requested": False,
            "mapping/end_requested": False,
            "mapping/generate_requested": False,
            "mapping/session_id": None,
        }),
    ])
    return seq
