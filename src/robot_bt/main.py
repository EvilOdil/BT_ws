"""Entry point: wires all subsystems together and runs the tree tick loop."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from pathlib import Path

from robot_bt.comms.mqtt_client import MQTTClient
from robot_bt.comms.ros2_bridge import ROS2Bridge
from robot_bt.comms.zenoh_client import ZenohClient
from robot_bt.config import load_config
from robot_bt.db.session import create_db_session
from robot_bt.tree.root import create_tree, setup_blackboard

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def tick_loop(
    tree,
    mqtt_client: MQTTClient,
    blackboard,
    tick_rate_s: float,
    shutdown_event: asyncio.Event,
) -> None:
    """Main tick loop: drain MQTT commands, tick the tree, repeat."""
    logger.info("Starting tick loop (rate=%.2fs)", tick_rate_s)

    while not shutdown_event.is_set():
        # Drain MQTT commands into blackboard (thread-safe)
        mqtt_client.drain_to_blackboard(blackboard)

        # Tick the behavior tree
        tree.tick()

        await asyncio.sleep(tick_rate_s)

    logger.info("Tick loop stopped")


async def async_main(config_path: str = "config/default.yaml") -> None:
    """Initialize all subsystems and run the tick loop."""
    config = load_config(config_path)
    robot_id = config["robot_id"]

    logger.info("=== Robot BT starting (robot_id=%s) ===", robot_id)

    # Database
    db_session_factory = create_db_session(config["database"])
    logger.info("Database connected")

    # Zenoh
    zenoh_client = ZenohClient(config["zenoh"])
    ros2_bridge = ROS2Bridge(zenoh_client, config)
    # Subscribe to the robot's current pose so NavigateToWaypoint can detect reach
    ros2_bridge.start_robot_pose_subscription()
    logger.info("Zenoh bridge initialized")

    # Initialize blackboard with default values
    blackboard = setup_blackboard()

    # MQTT
    mqtt_client = MQTTClient(config["mqtt"], robot_id, db_session_factory)
    mqtt_client.start()

    # Build and setup behavior tree
    tree = create_tree(ros2_bridge, mqtt_client, db_session_factory, config)
    tree.setup()

    logger.info("Behavior tree ready:")
    logger.info("\n%s", tree.root.name)

    # Shutdown handling
    shutdown_event = asyncio.Event()

    def handle_signal(sig: int, frame) -> None:
        logger.info("Signal %d received, shutting down...", sig)
        shutdown_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    # Run
    try:
        await tick_loop(
            tree,
            mqtt_client,
            blackboard,
            config.get("tick_rate_s", 0.1),
            shutdown_event,
        )
    finally:
        logger.info("Cleaning up...")
        mqtt_client.stop()
        zenoh_client.close()
        logger.info("=== Robot BT stopped ===")


def run() -> None:
    """CLI entry point."""
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config/default.yaml"

    if not Path(config_path).exists():
        logger.error("Config file not found: %s", config_path)
        sys.exit(1)

    asyncio.run(async_main(config_path))


if __name__ == "__main__":
    run()
