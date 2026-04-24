"""Entry point: initialises rclpy, sets up the py_trees_ros BehaviourTree,
and spins both the tree's introspection node and the ROS2 bridge in a
MultiThreadedExecutor so tick callbacks and service futures share one event loop.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import py_trees_ros
import py_trees_ros.exceptions
import rclpy
from rclpy.executors import MultiThreadedExecutor

from robot_bt.comms.mqtt_client import MQTTClient
from robot_bt.comms.ros2_bridge import ROS2Bridge
from robot_bt.config import load_config
from robot_bt.db.session import create_db_session
from robot_bt.tree.root import create_tree, setup_blackboard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main(config_path: str = "config/default.yaml") -> None:
    config = load_config(config_path)
    robot_id = config["robot_id"]

    logger.info("=== Robot BT starting (robot_id=%s) ===", robot_id)

    # ── rclpy ────────────────────────────────────────────────────────────
    rclpy.init()
    ros2_bridge = ROS2Bridge(config)

    # ── Database ─────────────────────────────────────────────────────────
    db_session_factory = create_db_session(config["database"])
    logger.info("Database connected")

    # ── Blackboard defaults ──────────────────────────────────────────────
    blackboard = setup_blackboard()

    # ── MQTT ─────────────────────────────────────────────────────────────
    mqtt_client = MQTTClient(config["mqtt"], robot_id, db_session_factory)
    mqtt_client.start()

    # ── Behavior tree ────────────────────────────────────────────────────
    tree = create_tree(ros2_bridge, mqtt_client, db_session_factory, config)

    try:
        # node_name sets the ROS namespace for snapshot stream services, which
        # is how py_trees_ros_viewer discovers this tree instance.
        tree.setup(node_name="robot_bt_tree", timeout=15.0)
    except py_trees_ros.exceptions.TimedOutError as e:
        logger.error("Failed to setup tree: %s", e)
        tree.shutdown()
        mqtt_client.stop()
        ros2_bridge.destroy_node()
        rclpy.try_shutdown()
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("Tree setup interrupted")
        tree.shutdown()
        mqtt_client.stop()
        ros2_bridge.destroy_node()
        rclpy.try_shutdown()
        sys.exit(1)

    if not ros2_bridge.wait_for_services(timeout_sec=5.0):
        logger.warning("One or more ROS2 services not yet available — continuing anyway")

    from robot_bt.tree.visualize import attach_live_printer
    attach_live_printer(tree)
    logger.info("Behavior tree ready")

    # Drain MQTT into blackboard before every tick (replaces the old pre-tick call
    # that was interleaved with time.sleep in the manual loop).
    tree.add_pre_tick_handler(lambda t: mqtt_client.drain_to_blackboard(blackboard))

    # ── Executor ─────────────────────────────────────────────────────────
    # Both nodes must share one executor so service response callbacks and the
    # tick timer callback are dispatched in the same thread pool — no races.
    executor = MultiThreadedExecutor()
    executor.add_node(tree.node)   # tree's introspection node (snapshot streams)
    executor.add_node(ros2_bridge) # service clients, publishers, pose subscriber

    tick_rate = config.get("tick_rate_s", 0.1)
    logger.info("Starting tick loop (rate=%.2fs)", tick_rate)
    tree.tick_tock(period_ms=tick_rate * 1000.0)

    try:
        executor.spin()
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        logger.info("Cleaning up...")
        tree.shutdown()
        mqtt_client.stop()
        ros2_bridge.destroy_node()
        rclpy.try_shutdown()
        logger.info("=== Robot BT stopped ===")


def run() -> None:
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config/default.yaml"
    if not Path(config_path).exists():
        logger.error("Config file not found: %s", config_path)
        sys.exit(1)
    main(config_path)


if __name__ == "__main__":
    run()
