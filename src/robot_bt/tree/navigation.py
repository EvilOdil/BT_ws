"""Autonomous navigation subtree behaviour nodes.

Sequence:
  1. CheckMissionRequested (guard)
  2. LoadMissionWaypoints (DB → blackboard)
  3. StartMolaSlam
  4. PublishInitialPose
  5. ReportStatus("mission active")
  6. WaypointLoop (Repeat decorator)
     └── WaypointSequence
         ├── GetNextWaypoint
         ├── SetGaitPattern
         ├── PublishGoalPose
         ├── WaitForNavResult
         └── ReportWaypointDone
  7. StopMolaSlam
  8. ReportMissionComplete
  9. ResetMissionFlags
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import py_trees

from robot_bt.comms.mqtt_client import MQTTClient
from robot_bt.comms.ros2_bridge import ROS2Bridge
from robot_bt.db.queries import get_mission_waypoints, log_event, update_mission_status
from robot_bt.schemas.mqtt_messages import MissionStatus, WaypointStatus
from robot_bt.tree.common import ReportStatus, ResetBlackboardKeys
from robot_bt.tree.guards import CheckBlackboardFlag

logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="bt-nav")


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
    """Start MOLA SLAM via Zenoh service call."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future: Future | None = None

    def initialise(self) -> None:
        self._future = _executor.submit(self._bridge.start_mola_slam)

    def update(self) -> py_trees.common.Status:
        if self._future is None:
            return py_trees.common.Status.FAILURE
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        try:
            result = self._future.result()
        except Exception as e:
            logger.error("MOLA start failed: %s", e)
            return py_trees.common.Status.FAILURE
        if result:
            session = self._db_factory()
            log_event(session, source="bt_node", event_type="mola_started", status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        return py_trees.common.Status.FAILURE

    def terminate(self, new_status: py_trees.common.Status) -> None:
        if new_status == py_trees.common.Status.INVALID and self._future and not self._future.done():
            self._future.cancel()


class StopMolaSlam(py_trees.behaviour.Behaviour):
    """Stop MOLA SLAM via Zenoh service call."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, db_session_factory: Any) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._db_factory = db_session_factory
        self._future: Future | None = None

    def initialise(self) -> None:
        self._future = _executor.submit(self._bridge.stop_mola_slam)

    def update(self) -> py_trees.common.Status:
        if self._future is None:
            return py_trees.common.Status.FAILURE
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        try:
            result = self._future.result()
        except Exception as e:
            logger.error("MOLA stop failed: %s", e)
            return py_trees.common.Status.FAILURE
        if result:
            session = self._db_factory()
            log_event(session, source="bt_node", event_type="mola_stopped", status="success", node_name=self.name)
            session.close()
            return py_trees.common.Status.SUCCESS
        return py_trees.common.Status.FAILURE

    def terminate(self, new_status: py_trees.common.Status) -> None:
        if new_status == py_trees.common.Status.INVALID and self._future and not self._future.done():
            self._future.cancel()


class PublishInitialPose(py_trees.behaviour.Behaviour):
    """Publish initial pose to /initialpose via Zenoh."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge, config: dict) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._config = config.get("initial_pose", {})

    def update(self) -> py_trees.common.Status:
        pos = self._config.get("position", {})
        ori = self._config.get("orientation", {})
        self._bridge.publish_initial_pose(
            frame_id=self._config.get("frame_id", "map"),
            pos_x=pos.get("x", 0.0),
            pos_y=pos.get("y", 0.0),
            pos_z=pos.get("z", 0.0),
            ori_z=ori.get("z", 0.0),
            ori_w=ori.get("w", 1.0),
            covariance=self._config.get("covariance"),
        )
        logger.info("Published initial pose")
        return py_trees.common.Status.SUCCESS


class GetNextWaypoint(py_trees.behaviour.Behaviour):
    """Pop the next waypoint from the blackboard list.

    Returns SUCCESS if a waypoint is available, FAILURE when all done.
    """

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
    """Set gait pattern via Zenoh service call for current waypoint."""

    def __init__(self, name: str, ros2_bridge: ROS2Bridge) -> None:
        super().__init__(name)
        self._bridge = ros2_bridge
        self._future: Future | None = None

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/current_waypoint", access=py_trees.common.Access.READ)

    def initialise(self) -> None:
        wp = self.bb.get("mission/current_waypoint")
        gait = wp.get("gait", 1)
        self._future = _executor.submit(self._bridge.set_gait, gait)

    def update(self) -> py_trees.common.Status:
        if self._future is None:
            return py_trees.common.Status.FAILURE
        if not self._future.done():
            return py_trees.common.Status.RUNNING
        try:
            result = self._future.result()
        except Exception as e:
            logger.error("Set gait failed: %s", e)
            return py_trees.common.Status.FAILURE
        return py_trees.common.Status.SUCCESS if result else py_trees.common.Status.FAILURE

    def terminate(self, new_status: py_trees.common.Status) -> None:
        if new_status == py_trees.common.Status.INVALID and self._future and not self._future.done():
            self._future.cancel()


class NavigateToWaypoint(py_trees.behaviour.Behaviour):
    """Publish goal pose to /goal_pose topic, then poll robot pose for proximity.

    Equivalent to running (per waypoint, with values from the DB):
      ros2 topic pub /goal_pose geometry_msgs/msg/PoseStamped "{...}" -1

    Returns SUCCESS when the robot is within `tolerance_m` of the target,
    FAILURE on timeout or abort request.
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
        """Publish the goal pose once (like `ros2 topic pub -1`)."""
        wp = self.bb.get("mission/current_waypoint")
        pos = wp["position"]
        ori = wp["orientation"]

        self._target = (pos["x"], pos["y"], pos["z"])
        self._start_time = time.monotonic()

        self._bridge.publish_goal_pose(
            frame_id=wp.get("frame_id", "map"),
            pos_x=pos["x"],
            pos_y=pos["y"],
            pos_z=pos["z"],
            ori_x=ori.get("x", 0.0),
            ori_y=ori.get("y", 0.0),
            ori_z=ori.get("z", 0.0),
            ori_w=ori.get("w", 1.0),
        )
        logger.info(
            "Goal pose published: (%.3f, %.3f, %.3f) frame=%s",
            pos["x"], pos["y"], pos["z"], wp.get("frame_id", "map"),
        )

    def update(self) -> py_trees.common.Status:
        # Abort check
        try:
            if self.bb.get("mission/abort_requested"):
                logger.warning("Mission abort requested during navigation")
                return py_trees.common.Status.FAILURE
        except KeyError:
            pass

        # Timeout check
        if time.monotonic() - self._start_time > self._timeout:
            logger.error("Waypoint navigation timed out after %.1fs", self._timeout)
            return py_trees.common.Status.FAILURE

        if self._target is None:
            return py_trees.common.Status.FAILURE

        # Proximity check against latest robot pose
        distance = self._bridge.distance_to(*self._target)
        if distance is None:
            logger.debug("No robot pose received yet, waiting...")
            return py_trees.common.Status.RUNNING

        if distance <= self._tolerance:
            logger.info("Waypoint reached (distance=%.3fm)", distance)
            return py_trees.common.Status.SUCCESS

        return py_trees.common.Status.RUNNING

    def terminate(self, new_status: py_trees.common.Status) -> None:
        self._target = None


class ReportWaypointDone(py_trees.behaviour.Behaviour):
    """Report waypoint completion via MQTT."""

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

        # Report waypoint status
        self._mqtt.publish_status(
            "waypoint",
            WaypointStatus(
                mission_id=mission_id,
                waypoint_index=index,
                label=wp.get("label"),
                status="reached",
                gait=wp.get("gait", 1),
            ),
        )

        # Report mission progress
        self._mqtt.publish_status(
            "mission",
            MissionStatus(
                mission_id=mission_id,
                status="active",
                waypoint_index=index,
                total_waypoints=total,
            ),
        )

        # Log to DB
        session = self._db_factory()
        log_event(
            session,
            source="bt_node",
            event_type="waypoint_reached",
            status="success",
            node_name=self.name,
            mission_id=mission_id,
            payload={"waypoint_index": index, "label": wp.get("label"), "gait": wp.get("gait")},
        )
        session.close()

        logger.info("Waypoint %d/%d reached", index, total)
        return py_trees.common.Status.SUCCESS


def create_navigation_subtree(
    ros2_bridge: ROS2Bridge,
    mqtt_client: MQTTClient,
    db_session_factory: Any,
    config: dict,
) -> py_trees.composites.Sequence:
    """Build the complete autonomous navigation subtree."""
    nav_seq = py_trees.composites.Sequence("Navigation", memory=True)

    nav_cfg = config.get("navigation", {})
    tolerance_m = nav_cfg.get("waypoint_tolerance_m", 0.5)
    timeout_s = nav_cfg.get("waypoint_timeout_s", 300.0)

    # Waypoint execution sequence (one iteration)
    wp_sequence = py_trees.composites.Sequence("WaypointExec", memory=True)
    wp_sequence.add_children(
        [
            GetNextWaypoint("GetWP"),
            SetGaitPattern("SetGait", ros2_bridge),
            NavigateToWaypoint("Navigate", ros2_bridge, tolerance_m, timeout_s),
            ReportWaypointDone("ReportWP", mqtt_client, db_session_factory),
        ]
    )

    # Loop until GetNextWaypoint returns FAILURE (all done)
    # Repeat with a high count; loop breaks when child sequence fails
    # (GetNextWaypoint fails when index >= total)
    wp_loop = py_trees.decorators.Repeat("WPLoop", child=wp_sequence, num_success=9999)

    # Wrap so that the "failure" (all waypoints done) becomes success for the parent
    wp_loop_wrapper = py_trees.decorators.FailureIsSuccess("WPLoopDone", child=wp_loop)

    nav_seq.add_children(
        [
            CheckBlackboardFlag("CheckMissionRequested", "mission/requested"),
            LoadMissionWaypoints("LoadWPs", db_session_factory),
            StartMolaSlam("StartMOLA", ros2_bridge, db_session_factory),
            PublishInitialPose("InitPose", ros2_bridge, config),
            ReportStatus(
                "ReportMissionStart",
                mqtt_client,
                "mission",
                {"status": "active"},
                db_session_factory,
            ),
            wp_loop_wrapper,
            StopMolaSlam("StopMOLA", ros2_bridge, db_session_factory),
            ReportStatus(
                "ReportMissionComplete",
                mqtt_client,
                "mission",
                {"status": "completed"},
                db_session_factory,
            ),
            ResetBlackboardKeys(
                "ResetMissionFlags",
                {
                    "mission/requested": False,
                    "mission/id": None,
                    "mission/waypoints": [],
                    "mission/current_wp_index": 0,
                    "mission/current_waypoint": None,
                    "mission/total_waypoints": 0,
                    "mission/abort_requested": False,
                },
            ),
        ]
    )

    return nav_seq
