"""Root behavior tree assembly.

Tree structure:
  [Root Selector (memory=True)]
  ├── [Mapping Sequence]
  ├── [Navigation Sequence]
  └── Idle (Running)

With memory=True: once a subtree is RUNNING, the selector stays on that subtree
until it completes. This prevents interrupting an active mapping or navigation
when a new command arrives.
"""

from __future__ import annotations

from typing import Any

import py_trees
import py_trees_ros.trees

from robot_bt.comms.mqtt_client import MQTTClient
from robot_bt.comms.ros2_bridge import ROS2Bridge
from robot_bt.tree.mapping import create_mapping_subtree
from robot_bt.tree.navigation import create_navigation_subtree


def create_tree(
    ros2_bridge: ROS2Bridge,
    mqtt_client: MQTTClient,
    db_session_factory: Any,
    config: dict,
) -> py_trees_ros.trees.BehaviourTree:
    """Build and return the complete behavior tree.

    Args:
        ros2_bridge: ROS2 communication bridge via Zenoh.
        mqtt_client: MQTT client for commands and status.
        db_session_factory: SQLAlchemy session factory.
        config: Full application config dict.

    Returns:
        A configured BehaviourTree ready for setup() and ticking.
    """
    root = py_trees.composites.Selector("Root", memory=True)

    # Mapping subtree — activated when mapping/requested is set via MQTT
    mapping = create_mapping_subtree(ros2_bridge, mqtt_client, db_session_factory)

    # Navigation subtree — activated when mission/requested is set via MQTT
    navigation = create_navigation_subtree(
        ros2_bridge, mqtt_client, db_session_factory, config
    )

    # Idle fallback — always returns RUNNING so the tree stays alive
    idle = py_trees.behaviours.Running("Idle")

    root.add_children([mapping, navigation, idle])

    tree = py_trees_ros.trees.BehaviourTree(root=root, unicode_tree_debug=True)
    return tree


def setup_blackboard() -> py_trees.blackboard.Client:
    """Initialize blackboard with all required keys and defaults."""
    bb = py_trees.blackboard.Client(name="Init")

    # Mapping keys
    for key in [
        "mapping/requested",
        "mapping/end_requested",
        "mapping/generate_requested",
        "mapping/abort_requested",
    ]:
        bb.register_key(key=key, access=py_trees.common.Access.WRITE)
        bb.set(key, False)

    bb.register_key(key="mapping/session_id", access=py_trees.common.Access.WRITE)
    bb.set("mapping/session_id", None)

    # Navigation keys
    for key in ["mission/requested", "mission/abort_requested"]:
        bb.register_key(key=key, access=py_trees.common.Access.WRITE)
        bb.set(key, False)

    bb.register_key(key="mission/id", access=py_trees.common.Access.WRITE)
    bb.set("mission/id", None)

    bb.register_key(key="mission/waypoints", access=py_trees.common.Access.WRITE)
    bb.set("mission/waypoints", [])

    bb.register_key(key="mission/current_wp_index", access=py_trees.common.Access.WRITE)
    bb.set("mission/current_wp_index", 0)

    bb.register_key(key="mission/current_waypoint", access=py_trees.common.Access.WRITE)
    bb.set("mission/current_waypoint", None)

    bb.register_key(key="mission/total_waypoints", access=py_trees.common.Access.WRITE)
    bb.set("mission/total_waypoints", 0)

    # System keys
    bb.register_key(key="system/estop", access=py_trees.common.Access.WRITE)
    bb.set("system/estop", False)

    return bb
