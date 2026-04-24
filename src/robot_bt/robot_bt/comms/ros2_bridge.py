"""ROS2 bridge: rclpy Node with all service clients, action clients, and publishers.

Runs as a Node that is spun in a background thread from main.py.
Behaviour nodes call call_async() and check future.done() each tick —
no blocking, no thread pool needed.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any

import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node

from example_interfaces.srv import AddTwoInts
from geometry_msgs.msg import PointStamped, PoseStamped, PoseWithCovarianceStamped
from mola_msgs.srv import MolaRuntimeParamSet
from std_srvs.srv import SetBool

logger = logging.getLogger(__name__)

MOLA_ACTIVE_PARAMS = "mola::LidarOdometry:lidar_odom:\n  active: true\n"
MOLA_INACTIVE_PARAMS = "mola::LidarOdometry:lidar_odom:\n  active: false\n"


class ROS2Bridge(Node):
    """Single rclpy Node that owns all ROS2 clients, publishers, and subscribers."""

    def __init__(self, config: dict) -> None:
        super().__init__("robot_bt")

        svc = config.get("ros2", {}).get("services", {})
        topics = config.get("ros2", {}).get("topics", {})
        actions = config.get("ros2", {}).get("actions", {})

        # ── Service clients ─────────────────────────────────────────────
        self.dlio_start_client = self.create_client(
            SetBool, svc.get("dlio_start", "/dlio/start")
        )
        self.dlio_stop_client = self.create_client(
            SetBool, svc.get("dlio_stop", "/dlio/stop")
        )
        self.mola_client = self.create_client(
            MolaRuntimeParamSet,
            svc.get("mola_runtime_param_set", "/mola_runtime_param_set"),
        )
        self.gait_client = self.create_client(
            AddTwoInts, svc.get("set_gait", "/set_gait")
        )

        # ── Publishers ──────────────────────────────────────────────────
        self.initial_pose_pub = self.create_publisher(
            PoseWithCovarianceStamped,
            topics.get("initial_pose", "/initialpose"),
            10,
        )
        self.goal_point_pub = self.create_publisher(
            PointStamped,
            topics.get("goal_point", "/goal_point"),
            10,
        )
        self.goal_pose_pub = self.create_publisher(
            PoseStamped,
            topics.get("goal_pose", "/goal_pose"),
            10,
        )

        # ── Robot pose subscriber (for waypoint reach detection) ────────
        self._pose_lock = threading.Lock()
        self._latest_pose: PoseStamped | None = None
        self.create_subscription(
            PoseStamped,
            topics.get("robot_pose", "/robot_pose"),
            self._on_robot_pose,
            10,
        )

        self._initial_pose_config = config.get("initial_pose", {})
        logger.info("ROS2Bridge node initialised")

    def wait_for_services(self, timeout_sec: float = 5.0) -> bool:
        """Wait until all required service clients become available or timeout."""
        clients = [
            self.dlio_start_client,
            self.dlio_stop_client,
            self.mola_client,
            self.gait_client,
        ]
        deadline = time.monotonic() + max(timeout_sec, 0.0)

        while time.monotonic() < deadline:
            if all(client.service_is_ready() for client in clients):
                return True
            for client in clients:
                if not client.service_is_ready():
                    client.wait_for_service(timeout_sec=0.1)
        return all(client.service_is_ready() for client in clients)

    # ── Callbacks ───────────────────────────────────────────────────────

    def _on_robot_pose(self, msg: PoseStamped) -> None:
        with self._pose_lock:
            self._latest_pose = msg

    # ── DLIO SLAM ───────────────────────────────────────────────────────

    def start_dlio_slam(self):
        """Return a Future for SetBool(True) on /dlio/start, or None if not ready."""
        if not self.dlio_start_client.service_is_ready():
            return None
        req = SetBool.Request()
        req.data = True
        return self.dlio_start_client.call_async(req)

    def stop_dlio_slam(self):
        """Return a Future for SetBool(False) on /dlio/stop, or None if not ready."""
        if not self.dlio_stop_client.service_is_ready():
            return None
        req = SetBool.Request()
        req.data = False
        return self.dlio_stop_client.call_async(req)

    # ── MOLA SLAM ───────────────────────────────────────────────────────

    def start_mola_slam(self):
        """Return a Future activating MOLA LidarOdometry, or None if not ready."""
        if not self.mola_client.service_is_ready():
            return None
        req = MolaRuntimeParamSet.Request()
        req.parameters = MOLA_ACTIVE_PARAMS
        return self.mola_client.call_async(req)

    def stop_mola_slam(self):
        """Return a Future deactivating MOLA LidarOdometry, or None if not ready."""
        if not self.mola_client.service_is_ready():
            return None
        req = MolaRuntimeParamSet.Request()
        req.parameters = MOLA_INACTIVE_PARAMS
        return self.mola_client.call_async(req)

    # ── Gait ────────────────────────────────────────────────────────────

    def set_gait(self, gait: int):
        """Return a Future for AddTwoInts(a=gait, b=0) on /set_gait, or None if not ready."""
        if not self.gait_client.service_is_ready():
            return None
        req = AddTwoInts.Request()
        req.a = gait
        req.b = 0
        return self.gait_client.call_async(req)

    # ── Topic publishers ────────────────────────────────────────────────

    def publish_initial_pose(self) -> None:
        """Publish PoseWithCovarianceStamped to /initialpose from config."""
        cfg = self._initial_pose_config
        pos_cfg = cfg.get("position", {})
        ori_cfg = cfg.get("orientation", {})
        cov = cfg.get("covariance", [0.0] * 36)

        msg = PoseWithCovarianceStamped()
        msg.header.frame_id = cfg.get("frame_id", "map")
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.pose.pose.position.x = pos_cfg.get("x", 0.0)
        msg.pose.pose.position.y = pos_cfg.get("y", 0.0)
        msg.pose.pose.position.z = pos_cfg.get("z", 0.0)
        msg.pose.pose.orientation.x = ori_cfg.get("x", 0.0)
        msg.pose.pose.orientation.y = ori_cfg.get("y", 0.0)
        msg.pose.pose.orientation.z = ori_cfg.get("z", 0.0)
        msg.pose.pose.orientation.w = ori_cfg.get("w", 1.0)
        msg.pose.covariance = list(cov)

        self.initial_pose_pub.publish(msg)
        logger.info("Published initial pose to /initialpose")

    def publish_goal_point(
        self,
        *,
        frame_id: str = "map",
        x: float = 0.0,
        y: float = 0.0,
        z: float = 0.0,
    ) -> None:
        """Publish PointStamped to /goal_point with only position (x, y, z).

        Equivalent to:
          ros2 topic pub /goal_point geometry_msgs/msg/PointStamped \\
            "{header: {stamp: {sec: 0, nanosec: 0}, frame_id: 'map'},
              point: {x: 2.0, y: 1.5, z: 0.0}}" -1
        """
        msg = PointStamped()
        msg.header.frame_id = frame_id
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.point.x = x
        msg.point.y = y
        msg.point.z = z

        self.goal_point_pub.publish(msg)
        logger.info("Published goal point: (%.3f, %.3f, %.3f) frame=%s", x, y, z, frame_id)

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
        """Publish PoseStamped to /goal_pose.

        Equivalent to:
          ros2 topic pub /goal_pose geometry_msgs/msg/PoseStamped \\
            "{header: {stamp: {sec: 0, nanosec: 0}, frame_id: 'map'}, ...}" -1
        """
        msg = PoseStamped()
        msg.header.frame_id = frame_id
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.pose.position.x = pos_x
        msg.pose.position.y = pos_y
        msg.pose.position.z = pos_z
        msg.pose.orientation.x = ori_x
        msg.pose.orientation.y = ori_y
        msg.pose.orientation.z = ori_z
        msg.pose.orientation.w = ori_w

        self.goal_pose_pub.publish(msg)
        logger.info("Published goal pose: (%.3f, %.3f, %.3f) frame=%s", pos_x, pos_y, pos_z, frame_id)

    # ── Pose helpers ────────────────────────────────────────────────────

    def get_robot_position(self) -> tuple[float, float, float] | None:
        """Return latest robot position (x, y, z), or None if not yet received."""
        with self._pose_lock:
            if self._latest_pose is None:
                return None
            p = self._latest_pose.pose.position
            return (p.x, p.y, p.z)

    def distance_to(self, tx: float, ty: float, tz: float) -> float | None:
        """Return 3D distance from the robot's latest position to (tx, ty, tz)."""
        pos = self.get_robot_position()
        if pos is None:
            return None
        return math.sqrt((pos[0]-tx)**2 + (pos[1]-ty)**2 + (pos[2]-tz)**2)
