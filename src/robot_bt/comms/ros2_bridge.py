"""High-level ROS2 operations via Zenoh bridge.

Wraps ZenohClient with typed methods for each ROS2 service/action/topic
the behavior tree needs.
"""

from __future__ import annotations

import logging
import math
import threading
from typing import Any

from robot_bt.comms.zenoh_client import ZenohClient
from robot_bt.serialization.custom_msgs import (
    MOLA_ACTIVE_PARAMS,
    MOLA_INACTIVE_PARAMS,
    deserialize_add_two_ints_response,
    deserialize_map_generation_result,
    deserialize_mola_runtime_param_set_response,
    serialize_add_two_ints_request,
    serialize_map_generation_goal,
    serialize_mola_runtime_param_set_request,
    serialize_rosbag_record_goal,
)
from robot_bt.serialization.geometry_msgs import (
    deserialize_pose_stamped,
    serialize_pose_stamped,
    serialize_pose_with_covariance_stamped,
)
from robot_bt.serialization.std_srvs import (
    deserialize_set_bool_response,
    serialize_set_bool_request,
)

logger = logging.getLogger(__name__)


class ROS2Bridge:
    """High-level interface to ROS2 backend through Zenoh."""

    def __init__(self, zenoh_client: ZenohClient, config: dict) -> None:
        self._zenoh = zenoh_client
        self._services = config.get("ros2", {}).get("services", {})
        self._actions = config.get("ros2", {}).get("actions", {})
        self._topics = config.get("ros2", {}).get("topics", {})

        # Latest robot pose from subscription (thread-safe)
        self._pose_lock = threading.Lock()
        self._latest_robot_pose: dict | None = None
        self._robot_pose_sub: Any = None

    def _svc(self, key: str) -> str:
        return self._services[key]

    def _topic(self, key: str) -> str:
        return self._topics[key]

    # ── SLAM Services ───────────────────────────────────────────────────

    def start_dlio_slam(self) -> bool:
        """Start DLIO SLAM algorithm via SetBool service."""
        svc = self._svc("dlio_start")
        payload = serialize_set_bool_request(True)
        reply = self._zenoh.call_service(svc, payload)
        if reply is None:
            return False
        result = deserialize_set_bool_response(reply)
        logger.info("DLIO start: %s", result)
        return result["success"]

    def stop_dlio_slam(self) -> bool:
        """Stop DLIO SLAM algorithm via SetBool service."""
        svc = self._svc("dlio_stop")
        payload = serialize_set_bool_request(False)
        reply = self._zenoh.call_service(svc, payload)
        if reply is None:
            return False
        result = deserialize_set_bool_response(reply)
        logger.info("DLIO stop: %s", result)
        return result["success"]

    def start_mola_slam(self) -> bool:
        """Activate MOLA LidarOdometry via MolaRuntimeParamSet service.

        Equivalent to:
          ros2 service call /mola_runtime_param_set mola_msgs/srv/MolaRuntimeParamSet \\
            "{parameters: \"mola::LidarOdometry:lidar_odom:\\n  active: true\\n\"}"
        """
        svc = self._svc("mola_runtime_param_set")
        payload = serialize_mola_runtime_param_set_request(MOLA_ACTIVE_PARAMS)
        reply = self._zenoh.call_service(svc, payload)
        if reply is None:
            return False
        result = deserialize_mola_runtime_param_set_response(reply)
        logger.info("MOLA activate: %s", result)
        return result["success"]

    def stop_mola_slam(self) -> bool:
        """Deactivate MOLA LidarOdometry via MolaRuntimeParamSet service.

        Equivalent to:
          ros2 service call /mola_runtime_param_set mola_msgs/srv/MolaRuntimeParamSet \\
            "{parameters: \"mola::LidarOdometry:lidar_odom:\\n  active: false\\n\"}"
        """
        svc = self._svc("mola_runtime_param_set")
        payload = serialize_mola_runtime_param_set_request(MOLA_INACTIVE_PARAMS)
        reply = self._zenoh.call_service(svc, payload)
        if reply is None:
            return False
        result = deserialize_mola_runtime_param_set_response(reply)
        logger.info("MOLA deactivate: %s", result)
        return result["success"]

    # ── Gait Service ────────────────────────────────────────────────────

    def set_gait(self, gait: int) -> bool:
        """Set gait pattern via AddTwoInts service (a=gait_id, b=0).

        Gait values: 1=walking, 2=run, 3=climb, 4=descent
        """
        svc = self._svc("set_gait")
        payload = serialize_add_two_ints_request(a=gait, b=0)
        reply = self._zenoh.call_service(svc, payload)
        if reply is None:
            return False
        result = deserialize_add_two_ints_response(reply)
        logger.info("Set gait to %d: response sum=%d", gait, result["sum"])
        return True

    # ── Topic Publishing ────────────────────────────────────────────────

    def publish_initial_pose(
        self,
        *,
        frame_id: str,
        pos_x: float,
        pos_y: float,
        pos_z: float,
        ori_x: float = 0.0,
        ori_y: float = 0.0,
        ori_z: float = 0.0,
        ori_w: float = 1.0,
        covariance: list[float] | None = None,
    ) -> None:
        """Publish PoseWithCovarianceStamped to /initialpose."""
        topic = self._topic("initial_pose")
        key_expr = f"rt{topic}"
        payload = serialize_pose_with_covariance_stamped(
            frame_id=frame_id,
            pos_x=pos_x,
            pos_y=pos_y,
            pos_z=pos_z,
            ori_x=ori_x,
            ori_y=ori_y,
            ori_z=ori_z,
            ori_w=ori_w,
            covariance=covariance,
        )
        self._zenoh.publish(key_expr, payload)
        logger.info("Published initial pose to %s", key_expr)

    def publish_goal_pose(
        self,
        *,
        frame_id: str,
        pos_x: float,
        pos_y: float,
        pos_z: float,
        ori_x: float = 0.0,
        ori_y: float = 0.0,
        ori_z: float = 0.0,
        ori_w: float = 1.0,
    ) -> None:
        """Publish PoseStamped goal to /goal_pose."""
        topic = self._topic("goal_pose")
        key_expr = f"rt{topic}"
        payload = serialize_pose_stamped(
            frame_id=frame_id,
            pos_x=pos_x,
            pos_y=pos_y,
            pos_z=pos_z,
            ori_x=ori_x,
            ori_y=ori_y,
            ori_z=ori_z,
            ori_w=ori_w,
        )
        self._zenoh.publish(key_expr, payload)
        logger.info(
            "Published goal pose to %s: (%.2f, %.2f, %.2f)", key_expr, pos_x, pos_y, pos_z
        )

    # ── Rosbag Recording ────────────────────────────────────────────────

    def start_rosbag_recording(self, topics: list[str] | None = None) -> bool:
        """Start rosbag recording via action goal through Zenoh.

        Sends goal to the rosbag_record action server.
        """
        if topics is None:
            topics = ["/lidar/points"]

        action = self._actions["rosbag_record"]
        goal_key = f"rq{action}/_action/send_goalRequest"
        payload = serialize_rosbag_record_goal(topics)
        reply = self._zenoh.call_service(goal_key.replace("Request", ""), payload)
        if reply is None:
            logger.error("Failed to start rosbag recording")
            return False
        logger.info("Rosbag recording started")
        return True

    def stop_rosbag_recording(self) -> bool:
        """Stop rosbag recording by canceling the action goal."""
        action = self._actions["rosbag_record"]
        cancel_key = f"rq{action}/_action/cancel_goalRequest"
        # Cancel goal with empty payload
        from robot_bt.serialization.std_srvs import serialize_trigger_request
        payload = serialize_trigger_request()
        reply = self._zenoh.call_service(cancel_key.replace("Request", ""), payload)
        if reply is None:
            logger.error("Failed to stop rosbag recording")
            return False
        logger.info("Rosbag recording stopped")
        return True

    # ── Map Generation ──────────────────────────────────────────────────

    def trigger_map_generation(self, bag_path: str = "") -> dict | None:
        """Trigger map generation via action goal.

        Returns result dict with 'success' and 'map_path' keys, or None on failure.
        """
        action = self._actions["map_generation"]
        goal_key = f"rq{action}/_action/send_goalRequest"
        payload = serialize_map_generation_goal(bag_path)
        reply = self._zenoh.call_service(
            goal_key.replace("Request", ""), payload, timeout_s=120.0
        )
        if reply is None:
            logger.error("Map generation failed or timed out")
            return None
        result = deserialize_map_generation_result(reply)
        logger.info("Map generation result: %s", result)
        return result

    # ── Robot Pose Subscription (for waypoint reach detection) ──────────

    def start_robot_pose_subscription(self) -> None:
        """Subscribe to the robot's current pose topic to enable proximity checks.

        The pose is published by SLAM (MOLA/DLIO) as PoseStamped.
        """
        topic = self._topics.get("robot_pose", "/robot_pose")
        key_expr = f"rt{topic}"

        def on_pose(sample: Any) -> None:
            try:
                pose = deserialize_pose_stamped(bytes(sample.payload))
                with self._pose_lock:
                    self._latest_robot_pose = pose
            except Exception:
                logger.exception("Failed to deserialize robot pose")

        self._robot_pose_sub = self._zenoh.subscribe(key_expr, on_pose)
        logger.info("Subscribed to robot pose at %s", key_expr)

    def get_robot_position(self) -> tuple[float, float, float] | None:
        """Return the latest robot position (x, y, z), or None if not received yet."""
        with self._pose_lock:
            if self._latest_robot_pose is None:
                return None
            pos = self._latest_robot_pose["position"]
            return (pos["x"], pos["y"], pos["z"])

    def distance_to(self, target_x: float, target_y: float, target_z: float) -> float | None:
        """Compute 3D distance from latest robot position to a target. None if no pose yet."""
        pos = self.get_robot_position()
        if pos is None:
            return None
        dx = pos[0] - target_x
        dy = pos[1] - target_y
        dz = pos[2] - target_z
        return math.sqrt(dx * dx + dy * dy + dz * dz)
