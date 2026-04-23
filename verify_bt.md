# Robot BT — Verification & Observation Guide

How to confirm the system is running correctly after launch.

---

## 1. Node and snapshot stream presence

Confirm both nodes are alive and the viewer discovery endpoint is registered:

```bash
ros2 node list
# expect: /robot_bt  /robot_bt_tree

ros2 service list | grep snapshot
# expect:
#   /robot_bt_tree/snapshot_streams/open
#   /robot_bt_tree/snapshot_streams/close
#   /robot_bt_tree/snapshot_streams/reconfigure
```

If `/robot_bt_tree` is missing, `tree.setup()` failed — check the startup
logs for `TimedOutError` or import errors.

---

## 2. Tick rate

The tree publishes one snapshot message per tick:

```bash
ros2 topic hz /robot_bt_tree/snapshots
# expect: ~10 Hz for tick_rate_s: 0.1 in config
```

A rate near 0 means `executor.spin()` was never reached. A rate much lower
than expected means the executor thread pool is saturated.

---

## 3. Live tree in the terminal

```bash
source /opt/ros/jazzy/setup.bash
ros2 run py_trees_ros py-trees-tree-watcher
```

With blackboard values shown alongside each node:

```bash
ros2 run py_trees_ros py-trees-tree-watcher --blackboard
```

Idle state (no active mission or mapping request):

```
Root [-]
├── Mapping [-]     FAILURE
├── Navigation [-]  FAILURE
└── Idle            RUNNING
```

Active navigation (after a mission/launch MQTT command):

```
Root [-]
├── Mapping [-]           FAILURE
└── Navigation [o]
    ├── CheckMissionReq   SUCCESS
    ├── LoadWPs           SUCCESS
    ├── StartMOLA         SUCCESS
    ├── InitPose          SUCCESS
    ├── ReportMissionStart SUCCESS
    └── WPLoop [o]
        └── WaypointExec [o]
            ├── GetWP     SUCCESS
            ├── SetGait   SUCCESS
            └── Navigate  RUNNING   ← polling /robot_pose distance
```

---

## 4. GUI viewer

```bash
source /opt/ros/jazzy/setup.bash
ros2 run py_trees_ros_viewer py_trees_ros_viewer
```

Select `robot_bt_tree` from the namespace dropdown. The tree renders live
with colour-coded node statuses on every tick. Most useful for tracing which
branch is active and why a sequence is failing.

If the dropdown is empty:
- Confirm `/robot_bt_tree` appears in `ros2 node list`
- Confirm `ros2 service list | grep snapshot` shows the open/close services
- Relaunch the viewer

---

## 5. Blackboard watcher

```bash
# List all registered keys
ros2 run py_trees_ros py-trees-blackboard-watcher --list

# Watch mission and mapping flags live
ros2 run py_trees_ros py-trees-blackboard-watcher \
  /mission/requested /mission/id /mapping/requested
```

This is the fastest way to confirm an MQTT command has reached the blackboard.
If a flag never toggles after an MQTT publish, the problem is in the MQTT
client or the `drain_to_blackboard` pre-tick handler — not the tree itself.

---

## 6. ROS2 topic and service health

```bash
# Services the bridge registered clients for
ros2 service list | grep -E "dlio|mola|set_gait"

# Manually call a service to confirm it responds end-to-end
ros2 service call /dlio/start std_srvs/srv/SetBool "{data: true}"
# expect: response: std_srvs.srv.SetBool_Response(success=True, message='...')

# Confirm robot pose subscription is receiving data
ros2 topic echo /robot_pose --once

# Confirm goal pose is being published when navigation is active
ros2 topic echo /goal_pose
```

---

## 7. Structured startup checklist

Run these in order after launch:

| Check | Command | Expected |
|---|---|---|
| Both nodes up | `ros2 node list` | `/robot_bt` and `/robot_bt_tree` listed |
| Snapshot stream registered | `ros2 service list \| grep snapshot` | `…/snapshot_streams/open` listed |
| Tick is running | `ros2 topic hz /robot_bt_tree/snapshots` | ~10 Hz |
| Blackboard initialised | `py-trees-blackboard-watcher --list` | All `mission/` and `mapping/` keys present |
| Services reachable | `ros2 service call /dlio/start std_srvs/srv/SetBool "{data: true}"` | `success=True` |
| Pose stream live | `ros2 topic echo /robot_pose --once` | Pose message arrives |

---

## 8. What bad states look like

| Symptom | Likely cause |
|---|---|
| `/robot_bt_tree` missing from `ros2 node list` | `tree.setup()` failed — check logs for `TimedOutError` |
| `ros2 topic hz /robot_bt_tree/snapshots` ≈ 0 Hz | Executor not spinning — check that nothing raised before `executor.spin()` |
| Blackboard watcher shows no keys | `setup_blackboard()` not called, or called after `tree.setup()` |
| MQTT flag never toggles | Mosquitto not running, wrong topic, or `drain_to_blackboard` not firing |
| Behavior stuck `RUNNING` forever | Service not responding — check `wait_for_service` warnings in startup logs |
| Viewer namespace dropdown empty | `py_trees_ros.trees.BehaviourTree` not used |
| Waypoint never reached | `/robot_pose` not published by backend, or `waypoint_tolerance_m` too tight |
| `TimedOutError` on startup | A service was not available within 15 s — confirm Zenoh bridge is connected |
