"""Autonomous navigation subtree behaviour nodes.

Service calls use rclpy call_async() futures checked each tick.
Goal points (x, y, z only) are published to /goal_point (geometry_msgs/msg/PointStamped).
Waypoint reach is detected by proximity to robot's current pose.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import py_trees

from robot_bt.comms.mqtt_client import MQTTClient
from robot_bt.comms.ros2_bridge import ROS2Bridge
from robot_bt.db.queries import get_mission_waypoints, log_event, update_mission_status
from robot_bt.schemas.mqtt_messages import MissionStatus, WaypointStatus
from robot_bt.tree.common import ReportStatus, ResetBlackboardKeys
from robot_bt.tree.guards import CheckBlackboardFlag

logger = logging.getLogger(__name__)


class LoadMissionWaypoints(py_trees.behaviour.Behaviour):
    """Load waypoints from DB into blackboard. SUCCESS if waypoints found."""

    def __init__(self, name: str, db_session_factory: Any) -> None:
        super().__init__(name)
        self._db_factory = db_session_factory

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/id", access=py_trees.common.Access.READ)
        self.bb.register_key(key="mission/waypoints", access=py_trees.common.Access.WRITE)
        self.bb.register_key(key="mission/current_wp_index", access=py_trees.common.Access.WRITE)
        self.bb.register_key(key="mission/total_waypoints", access=py_trees.common.Access.WRITE)

    def update(self) -> py_trees.common.Status:
        try:
            mission_id = self.bb.get("mission/id")
        except KeyError:
            logger.error("No mission_id on blackboard")
            return py_trees.common.Status.FAILURE

        session = self._db_factory()
        waypoints = get_mission_waypoints(session, mission_id)
        update_mission_status(session, mission_id, "active")
        session.close()

        if not waypoints:
            logger.error("No waypoints found for mission %s", mission_id)
            return py_trees.common.Status.FAILURE

        self.bb.set("mission/waypoints", waypoints)
        self.bb.set("mission/current_wp_index", 0)
        self.bb.set("mission/total_waypoints", len(waypoints))
        logger.info("Loaded %d waypoints for mission %s", len(waypoints), mission_id)
        return py_trees.common.Status.SUCCESS


class StartMolaSlam(py_trees.behaviour.Behaviour):
    """Activate MOLA LidarOdometry via /mola_runtime_param_set service.

    Stays RUNNING and retries each tick until the service becomes available.
    Can be aborted via mission/abort_requested flag.
    """

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future = None

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/abort_requested", access=py_trees.common.Access.READ)

    def initialise(self) -> None:
        self._future = None

    def update(self) -> py_trees.common.Status:
        try:
            if self.bb.get("mission/abort_requested"):
                logger.info("Mission abort requested")
                return py_trees.common.Status.FAILURE
        except KeyError:
            pass

        if self._future is None:
            self._future = self._bridge.start_mola_slam()
            if self._future is None:
                logger.debug("Waiting for /mola_runtime_param_set service...")
                return py_trees.common.Status.RUNNING
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        result = self._future.result()
        if result.success:
            session = self._db_factory()
            log_event(session, source="bt_node", event_type="mola_started",
                      status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        logger.error("MOLA activate failed: %s", result.message)
        return py_trees.common.Status.FAILURE


class StopMolaSlam(py_trees.behaviour.Behaviour):
    """Deactivate MOLA LidarOdometry via /mola_runtime_param_set service.

    Stays RUNNING and retries each tick until the service becomes available.
    Can be aborted via mission/abort_requested flag.
    """

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future = None

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/abort_requested", access=py_trees.common.Access.READ)

    def initialise(self) -> None:
        self._future = None

    def update(self) -> py_trees.common.Status:
        try:
            if self.bb.get("mission/abort_requested"):
                logger.info("Mission abort requested")
                return py_trees.common.Status.FAILURE
        except KeyError:
            pass

        if self._future is None:
            self._future = self._bridge.stop_mola_slam()
            if self._future is None:
                logger.debug("Waiting for /mola_runtime_param_set service...")
                return py_trees.common.Status.RUNNING
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        result = self._future.result()
        if result.success:
            session = self._db_factory()
            log_event(session, source="bt_node", event_type="mola_stopped",
                      status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        logger.error("MOLA deactivate failed: %s", result.message)
        return py_trees.common.Status.FAILURE


class PublishInitialPose(py_trees.behaviour.Behaviour):
    """Publish PoseWithCovarianceStamped to /initialpose (values from config)."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge

    def update(self) -> py_trees.common.Status:
        self._bridge.publish_initial_pose()
        return py_trees.common.Status.SUCCESS


class GetNextWaypoint(py_trees.behaviour.Behaviour):
    """Pop the next waypoint from the blackboard list. FAILURE when all done."""

    def __init__(self, name: str) -> None:
        super().__init__(name)

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/waypoints", access=py_trees.common.Access.READ)
        self.bb.register_key(key="mission/current_wp_index", access=py_trees.common.Access.WRITE)
        self.bb.register_key(key="mission/current_waypoint", access=py_trees.common.Access.WRITE)
        self.bb.register_key(key="mission/total_waypoints", access=py_trees.common.Access.READ)

    def update(self) -> py_trees.common.Status:
        waypoints = self.bb.get("mission/waypoints")
        index = self.bb.get("mission/current_wp_index")
        total = self.bb.get("mission/total_waypoints")

        if index >= total:
            logger.info("All %d waypoints completed", total)
            return py_trees.common.Status.FAILURE  # signals loop end

        wp = waypoints[index]
        self.bb.set("mission/current_waypoint", wp)
        self.bb.set("mission/current_wp_index", index + 1)
        logger.info("Waypoint %d/%d: %s", index + 1, total, wp.get("label", "unnamed"))
        return py_trees.common.Status.SUCCESS


class SetGaitPattern(py_trees.behaviour.Behaviour):
    """Call /set_gait (AddTwoInts: a=gait, b=0) for the current waypoint.

    Stays RUNNING and retries each tick until the service becomes available.
    Can be aborted via mission/abort_requested flag.

    Equivalent to:
      ros2 service call /set_gait example_interfaces/srv/AddTwoInts "{a: 1, b: 0}"
    """

    def __init__(self, name: str, ros2_bridge: ROS2Bridge) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._future = None
        self._gait = 1

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/current_waypoint", access=py_trees.common.Access.READ)
        self.bb.register_key(key="mission/abort_requested", access=py_trees.common.Access.READ)

    def initialise(self) -> None:
        wp = self.bb.get("mission/current_waypoint")
        self._gait = wp.get("gait", 1)
        self._future = None
        logger.info("Setting gait to %d for waypoint %s", self._gait, wp.get("label"))

    def update(self) -> py_trees.common.Status:
        try:
            if self.bb.get("mission/abort_requested"):
                logger.info("Mission abort requested")
                return py_trees.common.Status.FAILURE
        except KeyError:
            pass

        if self._future is None:
            self._future = self._bridge.set_gait(self._gait)
            if self._future is None:
                logger.debug("Waiting for /set_gait service...")
                return py_trees.common.Status.RUNNING
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        return py_trees.common.Status.SUCCESS


class NavigateToWaypoint(py_trees.behaviour.Behaviour):
    """Publish goal point to /goal_point and poll robot pose for proximity.

    Publishes once on initialise() to /goal_point topic as geometry_msgs/msg/PointStamped:
      ros2 topic pub /goal_point geometry_msgs/msg/PointStamped "{
        header: {stamp: {sec: 0, nanosec: 0}, frame_id: 'map'},
        point: {x: 2.0, y: 1.5, z: 0.0}
      }" -1

    Values are loaded from the database for the current mission/waypoint (x, y, z only).
    """

    def __init__(
        self,
        name: str,
        ros2_bridge: ROS2Bridge,
        tolerance_m: float,
        timeout_s: float,
    ) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._tolerance = tolerance_m
        self._timeout = timeout_s
        self._target: tuple[float, float, float] | None = None
        self._start_time: float = 0.0

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/current_waypoint", access=py_trees.common.Access.READ)
        self.bb.register_key(key="mission/abort_requested", access=py_trees.common.Access.READ)

    def initialise(self) -> None:
        """Publish the goal point once (fire-and-forget, like ros2 topic pub -1)."""
        wp = self.bb.get("mission/current_waypoint")
        self._target = (wp["x"], wp["y"], wp["z"])
        self._start_time = time.monotonic()

        self._bridge.publish_goal_point(
            frame_id=wp.get("frame_id", "map"),
            x=wp["x"],
            y=wp["y"],
            z=wp["z"],
        )

    def update(self) -> py_trees.common.Status:
        # Abort check
        try:
            if self.bb.get("mission/abort_requested"):
                logger.warning("Mission abort requested")
                return py_trees.common.Status.FAILURE
        except KeyError:
            pass

        # Timeout
        if time.monotonic() - self._start_time > self._timeout:
            logger.error("Waypoint timed out after %.1fs", self._timeout)
            return py_trees.common.Status.FAILURE

        # Proximity
        distance = self._bridge.distance_to(*self._target)
        if distance is None:
            return py_trees.common.Status.RUNNING  # no pose yet

        if distance <= self._tolerance:
            logger.info("Waypoint reached (distance=%.3fm)", distance)
            return py_trees.common.Status.SUCCESS

        return py_trees.common.Status.RUNNING

    def terminate(self, new_status: py_trees.common.Status) -> None:
        self._target = None


class ReportWaypointDone(py_trees.behaviour.Behaviour):
    """Publish waypoint and mission progress via MQTT, log to DB."""

    def __init__(self, name: str, mqtt_client: MQTTClient, db_session_factory: Any) -> None:
        super().__init__(name)
        self._mqtt = mqtt_client
        self._db_factory = db_session_factory

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/id", access=py_trees.common.Access.READ)
        self.bb.register_key(key="mission/current_wp_index", access=py_trees.common.Access.READ)
        self.bb.register_key(key="mission/current_waypoint", access=py_trees.common.Access.READ)
        self.bb.register_key(key="mission/total_waypoints", access=py_trees.common.Access.READ)

    def update(self) -> py_trees.common.Status:
        wp = self.bb.get("mission/current_waypoint")
        index = self.bb.get("mission/current_wp_index")
        mission_id = self.bb.get("mission/id")
        total = self.bb.get("mission/total_waypoints")

        self._mqtt.publish_status("waypoint", WaypointStatus(
            mission_id=mission_id,
            waypoint_index=index,
            waypoint_id=wp.get("id"),
            label=wp.get("label"),
            waypoint_type=wp.get("type", "terrain"),
            inspection=wp.get("inspection"),
            status="reached",
            gait=wp.get("gait", 1),
        ))
        self._mqtt.publish_status("mission", MissionStatus(
            mission_id=mission_id,
            status="active",
            waypoint_index=index,
            total_waypoints=total,
        ))

        session = self._db_factory()
        log_event(session, source="bt_node", event_type="waypoint_reached",
                  status="success", node_name=self.name, mission_id=mission_id,
                  payload={
                      "waypoint_id": wp.get("id"),
                      "waypoint_index": index,
                      "label": wp.get("label"),
                      "waypoint_type": wp.get("type", "terrain"),
                      "inspection": wp.get("inspection"),
                      "gait": wp.get("gait")
                  })
        session.close()

        logger.info("Waypoint %d/%d (%s, type=%s) reached", index, total, wp.get("id"), wp.get("type", "terrain"))
        return py_trees.common.Status.SUCCESS


def create_navigation_subtree(
    ros2_bridge: ROS2Bridge,
    mqtt_client: MQTTClient,
    db_session_factory: Any,
    config: dict,
) -> py_trees.composites.Sequence:
    """Build the complete autonomous navigation subtree."""
    nav_cfg = config.get("navigation", {})
    tolerance_m = nav_cfg.get("waypoint_tolerance_m", 0.5)
    timeout_s = nav_cfg.get("waypoint_timeout_s", 300.0)

    wp_sequence = py_trees.composites.Sequence("WaypointExec", memory=True)
    wp_sequence.add_children([
        GetNextWaypoint("GetWP"),
        SetGaitPattern("SetGait", ros2_bridge),
        NavigateToWaypoint("Navigate", ros2_bridge, tolerance_m, timeout_s),
        ReportWaypointDone("ReportWP", mqtt_client, db_session_factory),
    ])

    wp_loop = py_trees.decorators.Repeat("WPLoop", child=wp_sequence, num_success=9999)
    wp_loop_wrapper = py_trees.decorators.FailureIsSuccess("WPLoopDone", child=wp_loop)

    nav_seq = py_trees.composites.Sequence("Navigation", memory=True)
    nav_seq.add_children([
        CheckBlackboardFlag("CheckMissionRequested", "mission/requested"),
        LoadMissionWaypoints("LoadWPs", db_session_factory),
        StartMolaSlam("StartMOLA", ros2_bridge, db_session_factory),
        PublishInitialPose("InitPose", ros2_bridge),
        ReportStatus("ReportMissionStart", mqtt_client, "mission",
                     {"status": "active"}, db_session_factory),
        wp_loop_wrapper,
        StopMolaSlam("StopMOLA", ros2_bridge, db_session_factory),
        ReportStatus("ReportMissionComplete", mqtt_client, "mission",
                     {"status": "completed"}, db_session_factory),
        ResetBlackboardKeys("ResetMissionFlags", {
            "mission/requested": False,
            "mission/id": None,
            "mission/waypoints": [],
            "mission/current_wp_index": 0,
            "mission/current_waypoint": None,
            "mission/total_waypoints": 0,
            "mission/abort_requested": False,
        }),
    ])
    return nav_seq
