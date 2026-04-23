# Robot BT — Setup Guide

---

## Architecture

```
Backend Computer (192.168.8.181)            BT Computer (Ubuntu 24.04 + ROS2 Jazzy)
┌────────────────────────────────┐          ┌──────────────────────────────────────────┐
│  ROS2 Jazzy                    │          │  ROS2 Jazzy                              │
│  MOLA SLAM (/mola_runtime_...) │          │  robot_bt      (ROS2Bridge rclpy Node)   │
│  DLIO       (/dlio/start|stop) │          │  robot_bt_tree (py_trees_ros tree node)  │
│  /set_gait                     │          │    both spun by MultiThreadedExecutor    │
│  /goal_pose  /initialpose      │          │  zenoh-bridge-ros2dds                    │
│  zenoh-bridge-ros2dds          │◀─TCP────▶│    -e tcp/192.168.8.181:7447             │
│  (listens :7447)               │  7447    │                                          │
└────────────────────────────────┘          └──────────────────────────────────────────┘
```

192.168.8.181  =  backend computer IP  
The BT computer connects TO the backend via `-e tcp/192.168.8.181:7447`.  
The two Zenoh bridges peer their DDS domains so rclpy on the BT computer
can call services and publish topics running on the backend.

Two ROS2 nodes run in the same process:
- `robot_bt` — owns all service clients, publishers, and the pose subscriber (`ROS2Bridge`)
- `robot_bt_tree` — created by `py_trees_ros.trees.BehaviourTree`; exposes snapshot stream
  services that the py_trees_ros_viewer connects to

---

## Part 1 — BT Computer: System Installation

### 1.1  Install ROS2 Jazzy

```bash
# Set locale
sudo apt update && sudo apt install -y locales
sudo locale-gen en_US en_US.UTF-8
sudo update-locale LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8
export LANG=en_US.UTF-8

# Add ROS2 apt repository
sudo apt install -y software-properties-common curl
sudo add-apt-repository universe
curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key \
  -o /usr/share/keyrings/ros-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) \
  signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] \
  http://packages.ros.org/ros2/ubuntu \
  $(. /etc/os-release && echo $UBUNTU_CODENAME) main" \
  | sudo tee /etc/apt/sources.list.d/ros2.list > /dev/null

# Install ROS2 Jazzy desktop
sudo apt update
sudo apt install -y ros-jazzy-desktop python3-colcon-common-extensions
```

### 1.2  Install ROS2 message and py_trees packages

```bash
sudo apt install -y \
  ros-jazzy-rclpy \
  ros-jazzy-geometry-msgs \
  ros-jazzy-std-srvs \
  ros-jazzy-example-interfaces \
  ros-jazzy-py-trees-ros \
  ros-jazzy-py-trees-ros-interfaces
```

### 1.3  Install mola_msgs

Ask the backend developer for the exact `mola_msgs` package they use.
If available as a binary:
```bash
sudo apt install -y ros-jazzy-mola-msgs
```

If not available as a binary, build from source:
```bash
source /opt/ros/jazzy/setup.bash
mkdir -p ~/ros2_ws/src && cd ~/ros2_ws/src
git clone https://github.com/MOLAorg/mola_msgs.git
cd ~/ros2_ws
colcon build --packages-select mola_msgs
# Source this workspace every time alongside ROS2:
source ~/ros2_ws/install/setup.bash
```

### 1.4  Install py_trees_ros_viewer

```bash
sudo apt install -y ros-jazzy-py-trees-ros-viewer
```

### 1.5  Install zenoh-bridge-ros2dds

```bash
sudo apt install -y ros-jazzy-zenoh-bridge-ros2dds
```

Verify it installed:
```bash
source /opt/ros/jazzy/setup.bash
zenoh-bridge-ros2dds --help | head -5
```

### 1.6  Install PostgreSQL

```bash
sudo apt install -y postgresql postgresql-contrib
sudo systemctl enable postgresql
sudo systemctl start postgresql

# Verify
sudo systemctl status postgresql | grep "active (running)"
```

### 1.7  Install Mosquitto (MQTT broker)

```bash
sudo apt install -y mosquitto mosquitto-clients
sudo systemctl enable mosquitto
sudo systemctl start mosquitto

# Verify
sudo systemctl status mosquitto | grep "active (running)"
```

### 1.8  Install Python dependencies

```bash
sudo apt install -y python3-pip python3-venv

cd /home/odilj/Documents/BT_ws
source /opt/ros/jazzy/setup.bash

# If you built mola_msgs from source, also source that workspace:
# source ~/ros2_ws/install/setup.bash

pip install -e .
```

---

## Part 2 — Database Setup

### 2.1  Create user and database

```bash
sudo -u postgres psql <<EOF
CREATE USER robot WITH PASSWORD 'changeme';
CREATE DATABASE robot_bt OWNER robot;
\q
EOF
```

### 2.2  Apply the schema

```bash
psql -U robot -h localhost -d robot_bt \
  -f /home/odilj/Documents/BT_ws/sql/schema.sql
# Prompted for password: changeme
```

### 2.3  Verify tables exist

```bash
psql -U robot -h localhost -d robot_bt -c "\dt"
```

Expected output:
```
 Schema |      Name        | Type  | Owner
--------+------------------+-------+-------
 public | event_logs       | table | robot
 public | mapping_sessions | table | robot
 public | missions         | table | robot
 public | waypoints        | table | robot
```

### 2.4  Insert a test mission

```bash
psql -U robot -h localhost -d robot_bt <<EOF
INSERT INTO missions (id, name, status) VALUES
  ('a1b2c3d4-0000-0000-0000-000000000001', 'mission_01', 'created');

INSERT INTO waypoints
  (mission_id, sequence_order, label, pos_x, pos_y, pos_z, ori_z, ori_w, gait)
VALUES
  ('a1b2c3d4-0000-0000-0000-000000000001', 0, 'wp_1', 2.0,  1.5, 0.0, 0.0, 1.0, 1),
  ('a1b2c3d4-0000-0000-0000-000000000001', 1, 'wp_2', 5.0,  3.0, 0.0, 0.0, 1.0, 2),
  ('a1b2c3d4-0000-0000-0000-000000000001', 2, 'wp_3', 8.0, -1.0, 0.0, 0.0, 1.0, 3);
EOF
```

Gait values: 1=walking  2=run  3=climb  4=descent

---

## Part 3 — Connect to the Backend via Zenoh Bridge

### 3.1  Verify network connectivity first

```bash
ping -c 3 192.168.8.181
# All 3 packets should reply. If not — fix network before continuing.

nc -zv 192.168.8.181 7447
# Expected: Connection to 192.168.8.181 7447 port [tcp] succeeded!
# If this fails — the backend bridge is not running or port is blocked.
```

### 3.2  Start the Zenoh bridge on the BT computer

Open a dedicated terminal — keep this running the whole time:

```bash
source /opt/ros/jazzy/setup.bash
zenoh-bridge-ros2dds -e tcp/192.168.8.181:7447
```

You should see output like:
```
zenoh-bridge-ros2dds ... connecting to tcp/192.168.8.181:7447
```

### 3.3  Verify ROS2 services are visible  ← CRITICAL CHECK

Open a new terminal and run:

```bash
source /opt/ros/jazzy/setup.bash
ros2 service list
```

Expected — you should see the backend services:
```
/mola_runtime_param_set
/dlio/start
/dlio/stop
/set_gait
```

If this list is empty or missing services:
- Confirm the backend's zenoh-bridge-ros2dds is running
- Re-check `nc -zv 192.168.8.181 7447`
- Try restarting the BT-side bridge

### 3.4  Manually test the MOLA service call

Before running the BT, manually confirm the service works end-to-end:

```bash
source /opt/ros/jazzy/setup.bash

# Activate MOLA SLAM
ros2 service call /mola_runtime_param_set mola_msgs/srv/MolaRuntimeParamSet \
  "{parameters: \"mola::LidarOdometry:lidar_odom:\n  active: true\n\"}"

# Expected response:
# response: mola_msgs.srv.MolaRuntimeParamSet_Response(success=True, message='...')

# Deactivate
ros2 service call /mola_runtime_param_set mola_msgs/srv/MolaRuntimeParamSet \
  "{parameters: \"mola::LidarOdometry:lidar_odom:\n  active: false\n\"}"
```

If this works manually, the BT will be able to call it.

---

## Part 4 — Configure the BT

### 4.1  Create your .env file

```bash
cd /home/odilj/Documents/BT_ws
cp .env.example .env
```

Edit `.env`:
```
DB_HOST=localhost
DB_PORT=5432
DB_NAME=robot_bt
DB_USER=robot
DB_PASSWORD=changeme

MQTT_HOST=localhost
MQTT_PORT=1883

ROBOT_ID=robot_01
```

### 4.2  Verify config/default.yaml matches your setup

Key values to check:

```yaml
robot_id: "robot_01"
tick_rate_s: 0.1

database:
  url: "postgresql+psycopg2://robot:changeme@localhost:5432/robot_bt"

ros2:
  services:
    mola_runtime_param_set: "/mola_runtime_param_set"
    set_gait: "/set_gait"
    dlio_start: "/dlio/start"
    dlio_stop: "/dlio/stop"
  topics:
    initial_pose: "/initialpose"
    goal_pose: "/goal_pose"
    robot_pose: "/robot_pose"
```

---

## Part 5 — Launch Everything

You need **4 terminals** open simultaneously (5 if using the viewer).

### Terminal 1 — Zenoh bridge (keep running)

```bash
source /opt/ros/jazzy/setup.bash
zenoh-bridge-ros2dds -e tcp/192.168.8.181:7447
```

### Terminal 2 — MQTT monitor (optional but useful)

```bash
mosquitto_sub -t "robot/#" -v
```

This prints every command and status message in real time.

### Terminal 3 — Launch the behavior tree

```bash
cd /home/odilj/Documents/BT_ws
source /opt/ros/jazzy/setup.bash

# If you built mola_msgs from source, also source that:
# source ~/ros2_ws/install/setup.bash

export $(cat .env | xargs)
robot-bt config/default.yaml
```

Expected startup output:
```
[INFO] === Robot BT starting (robot_id=robot_01) ===
[INFO] Database connected
[INFO] ROS2Bridge node initialised
[INFO] Behavior tree ready
[INFO] Starting tick loop (rate=0.10s)
```

If you see errors at this point, check:
- `ModuleNotFoundError: rclpy` → forgot to `source /opt/ros/jazzy/setup.bash`
- `ModuleNotFoundError: mola_msgs` → mola_msgs not installed, see Part 1.3
- `TimedOutError` during tree setup → a service is not available; confirm Zenoh bridge is connected (Part 3.3)
- `could not connect to server` (DB) → PostgreSQL not running: `sudo systemctl start postgresql`
- `Connection refused` (MQTT) → Mosquitto not running: `sudo systemctl start mosquitto`

### Terminal 4 — Send a mission launch command

```bash
mosquitto_pub \
  -t "robot/robot_01/cmd/mission/launch" \
  -m '{"mission_id": "a1b2c3d4-0000-0000-0000-000000000001"}'
```

### Terminal 5 — py_trees_ros_viewer (optional, live GUI)

```bash
source /opt/ros/jazzy/setup.bash
ros2 run py_trees_ros_viewer py_trees_ros_viewer
```

Select `robot_bt_tree` from the namespace dropdown. The tree updates live on every tick with colour-coded node statuses.

---

## Part 6 — Verify the System is Running

### 6.1  Node and snapshot stream presence

```bash
ros2 node list
# expect: /robot_bt  /robot_bt_tree

ros2 service list | grep snapshot
# expect: /robot_bt_tree/snapshot_streams/open (and close, reconfigure)
```

### 6.2  Tick rate

```bash
ros2 topic hz /robot_bt_tree/snapshots
# expect: ~10 Hz for tick_rate_s: 0.1
```

A rate near 0 means the executor is not spinning.

### 6.3  Live tree state in terminal

```bash
source /opt/ros/jazzy/setup.bash
ros2 run py_trees_ros py-trees-tree-watcher
# with blackboard values alongside:
ros2 run py_trees_ros py-trees-tree-watcher --blackboard
```

Idle state (no active mission or mapping):
```
Root [-]
├── Mapping [-]     FAILURE
├── Navigation [-]  FAILURE
└── Idle            RUNNING
```

### 6.4  Blackboard watcher

```bash
# List all registered keys
ros2 run py_trees_ros py-trees-blackboard-watcher --list

# Watch mission and mapping flags live
ros2 run py_trees_ros py-trees-blackboard-watcher \
  /mission/requested /mission/id /mapping/requested
```

### 6.5  ROS2 topic health

```bash
# Confirm the bridge is receiving robot pose
ros2 topic echo /robot_pose --once

# Confirm goal pose is published when navigation is active
ros2 topic echo /goal_pose
```

---

## Part 7 — What Happens After Mission Launch

Watch Terminal 2 (MQTT monitor) and Terminal 3 (BT logs) as this unfolds:

```
Step 1   MQTT received
           bb[mission/requested] = True
           bb[mission/id] = "a1b2c3d4-..."

Step 2   LoadMissionWaypoints
           DB query → 3 waypoints loaded into blackboard

Step 3   StartMolaSlam
           rclpy service call → /mola_runtime_param_set
           parameters: "mola::LidarOdometry:lidar_odom:\n  active: true\n"
           RUNNING until future.done() → SUCCESS

Step 4   PublishInitialPose
           rclpy publisher → /initialpose (PoseWithCovarianceStamped)

Step 5   MQTT status published
           topic : robot/robot_01/status/mission
           payload: {"mission_id": "...", "status": "active",
                     "waypoint_index": 0, "total_waypoints": 3}

── Waypoint 1 (walking) ──────────────────────────────────────────
Step 6   SetGaitPattern
           rclpy service call → /set_gait (AddTwoInts a=1 b=0)

Step 7   NavigateToWaypoint
           rclpy publisher → /goal_pose
           PoseStamped: frame=map  x=2.0  y=1.5  z=0.0
           Polls /robot_pose until distance < 0.5 m

Step 8   MQTT status published
           topic : robot/robot_01/status/waypoint
           payload: {"waypoint_index": 1, "label": "wp_1",
                     "status": "reached", "gait": 1}

── Waypoint 2 (run)     gait=2   goal=(5.0,  3.0, 0.0) ─────────
── Waypoint 3 (climb)   gait=3   goal=(8.0, -1.0, 0.0) ─────────

Step 9   StopMolaSlam
           rclpy service call → /mola_runtime_param_set
           parameters: "mola::LidarOdometry:lidar_odom:\n  active: false\n"

Step 10  MQTT status published
           topic : robot/robot_01/status/mission
           payload: {"status": "completed", "waypoint_index": 3,
                     "total_waypoints": 3}
```

---

## Part 8 — Other MQTT Commands

```bash
# Abort a running mission
mosquitto_pub -t "robot/robot_01/cmd/mission/abort" -m '{}'

# Start mapping mode
mosquitto_pub -t "robot/robot_01/cmd/mapping/start" -m '{}'

# Stop rosbag recording
mosquitto_pub -t "robot/robot_01/cmd/mapping/end" -m '{}'

# Trigger map generation
mosquitto_pub -t "robot/robot_01/cmd/mapping/generate" -m '{}'
```

---

## Part 9 — Verify Mission Logged in Database

After the mission completes, confirm events were logged:

```bash
psql -U robot -h localhost -d robot_bt \
  -c "SELECT timestamp, event_type, status FROM event_logs ORDER BY timestamp;"
```

Check mission status:
```bash
psql -U robot -h localhost -d robot_bt \
  -c "SELECT id, name, status, updated_at FROM missions;"
```

---

## Quick Troubleshooting Reference

| Symptom | Likely cause | Fix |
|---|---|---|
| `ros2 service list` empty | Zenoh bridge not connected | Re-run Terminal 1, check `nc -zv 192.168.8.181 7447` |
| `TimedOutError` on startup | Service not available during tree setup | Confirm Zenoh bridge is up and backend services are running (Part 3.3) |
| `/robot_bt_tree` not in `ros2 node list` | `tree.setup()` failed | Check logs for `TimedOutError` or import errors |
| `ros2 topic hz /robot_bt_tree/snapshots` ≈ 0 | Executor not spinning | Check that no exception was raised before `executor.spin()` |
| Behavior stuck `RUNNING` forever | Service not responding | Check `wait_for_service` warnings in logs; test manually (Part 3.4) |
| `ModuleNotFoundError: rclpy` | ROS2 not sourced | `source /opt/ros/jazzy/setup.bash` |
| `ModuleNotFoundError: mola_msgs` | Package not installed | See Part 1.3 |
| DB connection refused | PostgreSQL stopped | `sudo systemctl start postgresql` |
| MQTT commands not received | Mosquitto stopped or flag not toggling | `sudo systemctl start mosquitto`; use blackboard watcher to confirm |
| Waypoint never reached | `/robot_pose` not published | Check backend is publishing pose; adjust `waypoint_tolerance_m` in config |
| Viewer shows no namespaces | `py_trees_ros.trees.BehaviourTree` not used | Confirm `robot_bt_tree` node is listed by `ros2 node list` |
