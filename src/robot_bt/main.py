"""Entry point: initialises rclpy, spins the ROS2 node in a background thread,
and runs the behavior tree tick loop on the main thread.
"""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time
from pathlib import Path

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

    executor = MultiThreadedExecutor()
    executor.add_node(ros2_bridge)

    # Spin rclpy in a daemon thread — processes service responses and subscriptions
    spin_thread = threading.Thread(target=executor.spin, daemon=True, name="rclpy-spin")
    spin_thread.start()
    logger.info("rclpy spinning (MultiThreadedExecutor)")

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
    tree.setup()
    logger.info("Behavior tree ready")

    # ── Shutdown handling ────────────────────────────────────────────────
    _shutdown = threading.Event()

    def handle_signal(sig, frame):
        logger.info("Signal %d received, shutting down...", sig)
        _shutdown.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    # ── Tick loop ────────────────────────────────────────────────────────
    tick_rate = config.get("tick_rate_s", 0.1)
    logger.info("Starting tick loop (rate=%.2fs)", tick_rate)

    try:
        while not _shutdown.is_set():
            mqtt_client.drain_to_blackboard(blackboard)
            tree.tick()
            time.sleep(tick_rate)
    finally:
        logger.info("Cleaning up...")
        mqtt_client.stop()
        executor.shutdown()
        ros2_bridge.destroy_node()
        rclpy.shutdown()
        logger.info("=== Robot BT stopped ===")


def run() -> None:
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config/default.yaml"
    if not Path(config_path).exists():
        logger.error("Config file not found: %s", config_path)
        sys.exit(1)
    main(config_path)


if __name__ == "__main__":
    run()
