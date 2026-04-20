# Robot BT — Setup Guide

---

## Architecture

```
Backend Computer (192.168.8.181)            BT Computer (Docker host)
┌────────────────────────────────┐          ┌──────────────────────────────────────────┐
│  ROS2 Humble                   │          │  Docker Compose stack                    │
│  MOLA SLAM (/mola_runtime_...) │          │  ┌────────────────────────────────────┐  │
│  DLIO       (/dlio/start|stop) │          │  │ robot-bt container                 │  │
│  /set_gait                     │          │  │   rclpy Node (robot-bt)            │  │
│  /goal_pose  /initialpose      │          │  │   ↕  DDS via loopback (lo)        │  │
│  zenoh-bridge-ros2dds          │◀─TCP────▶│  │   zenoh-bridge-ros2dds             │  │
│  (listens :7447)               │  7447    │  └────────────────────────────────────┘  │
└────────────────────────────────┘          │  postgres:15-alpine  (bt_postgres)       │
                                            │  eclipse-mosquitto:2 (bt_mosquitto)      │
                                            └──────────────────────────────────────────┘
```

192.168.8.181 = backend computer IP.  
`zenoh-bridge-ros2dds` runs inside `robot-bt` and peers with the backend via TCP so
the rclpy node can call backend services and publish topics as if they were local.

---

## Docker Quick Start (Recommended)

### Prerequisites

- Docker Engine 24+ and Docker Compose v2 (`docker compose version`)
- Network access to the backend at 192.168.8.181:7447

### Step 1 — Create your .env file

```bash
cd /home/odilj/Documents/BT_ws
cp .env.docker .env
```

Edit `.env` — at minimum set a real `DB_PASSWORD`:

```dotenv
ZENOH_BACKEND_IP=192.168.8.181
ZENOH_BACKEND_PORT=7447

ROBOT_ID=robot_01

DB_PORT=5432
DB_NAME=robot_bt
DB_USER=robot
DB_PASSWORD=changeme          # change this

MQTT_PORT=1883
MQTT_USER=
MQTT_PASSWORD=
```

`DB_HOST` and `MQTT_HOST` are set automatically by `docker-compose.yml` to the
compose service names (`postgres` / `mosquitto`); do not override them here.

### Step 2 — Build and start

```bash
docker compose up -d --build
```

This builds the `robot-bt` image (first run takes ~5–10 min while installing
ROS2 packages and optionally building `mola_msgs` from source), then starts all
three containers. On subsequent runs the image is cached and starts in seconds.

Watch startup progress:

```bash
docker compose logs -f
```

Expected sequence:
```
bt_postgres   | database system is ready to accept connections
bt_mosquitto  | mosquitto version 2.x running
bt_main       | [entrypoint] Starting zenoh-bridge-ros2dds -> tcp/192.168.8.181:7447
bt_main       | [zenoh] zenoh-bridge-ros2dds ...
bt_main       | [entrypoint] Backend reachable, giving bridge 2s to handshake
bt_main       | [INFO] rclpy spinning (MultiThreadedExecutor)
bt_main       | [INFO] Database connected
bt_main       | [INFO] MQTT client started, connecting to mosquitto:1883
bt_main       | [INFO] Behavior tree ready
bt_main       | [INFO] Starting tick loop (rate=0.10s)
```

### Step 3 — Verify ROS2 services are visible (critical check)

```bash
docker exec -it bt_main bash -c \
  "source /opt/ros/humble/setup.bash && ros2 service list"
```

Expected — backend services should appear:
```
/mola_runtime_param_set
/dlio/start
/dlio/stop
/set_gait
```

If empty: check that the backend's `zenoh-bridge-ros2dds` is running and
`ZENOH_BACKEND_IP:ZENOH_BACKEND_PORT` is reachable from the Docker host:
```bash
nc -zv 192.168.8.181 7447
```

### Step 4 — Insert a test mission

```bash
docker exec -it bt_postgres psql -U robot -d robot_bt <<EOF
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

### Step 5 — Launch a mission

From the Docker host (requires `mosquitto-clients`):

```bash
mosquitto_pub -h localhost \
  -t "robot/robot_01/cmd/mission/launch" \
  -m '{"mission_id": "a1b2c3d4-0000-0000-0000-000000000001"}'
```

Watch `docker logs -f bt_main` to see the BT execute.

### Useful commands

```bash
# Stop the stack (data is preserved in the postgres volume)
docker compose down

# Full reset including database volume
docker compose down -v

# Rebuild after code changes
docker compose up -d --build robot-bt

# Tail logs for a single service
docker logs -f bt_main

# Open a shell inside the robot-bt container
docker exec -it bt_main bash

# Query event log from host
docker exec -it bt_postgres psql -U robot -d robot_bt \
  -c "SELECT timestamp, event_type, status FROM event_logs ORDER BY timestamp;"
```

---

## Docker Container — Dependencies Reference

The `robot-bt` image installs everything it needs automatically.
No host-side ROS2 installation is required.

| Dependency | How it's installed |
|---|---|
| ROS2 Humble base | `FROM ros:humble-ros-base-jammy` |
| rclpy, geometry-msgs, std-srvs, example-interfaces | `apt ros-humble-*` |
| zenoh-bridge-ros2dds | Eclipse Zenoh debian repo (`download.eclipse.org/zenoh/debian-repo`) |
| rmw-cyclonedds-cpp | `apt ros-humble-rmw-cyclonedds-cpp` |
| mola_msgs | `git clone MOLAorg/mola_msgs` + `colcon build` from source (always) |
| py-trees, paho-mqtt, sqlalchemy, psycopg2, pydantic, pyyaml | `pip install` in image |
| PostgreSQL 15 | `postgres:15-alpine` image |
| Mosquitto 2 | `eclipse-mosquitto:2` image |

CycloneDDS is configured (`config/cyclonedds.xml`) to bind DDS only to the
loopback interface inside the container. This keeps the rclpy node and the
zenoh bridge on the same DDS domain without leaking multicast onto the Docker
bridge network.

---

## Other MQTT Commands

```bash
# All commands sent from host with mosquitto-clients:

# Abort a running mission
mosquitto_pub -h localhost -t "robot/robot_01/cmd/mission/abort" -m '{}'

# Start mapping mode
mosquitto_pub -h localhost -t "robot/robot_01/cmd/mapping/start" -m '{}'

# Stop rosbag recording
mosquitto_pub -h localhost -t "robot/robot_01/cmd/mapping/end" -m '{}'

# Trigger map generation
mosquitto_pub -h localhost -t "robot/robot_01/cmd/mapping/generate" -m '{}'

# Emergency stop
mosquitto_pub -h localhost -t "robot/robot_01/cmd/system/estop" -m '{}'
```

---

## What Happens After Mission Launch

```
Step 1   MQTT received
           bb[mission/requested] = True
           bb[mission/id] = "a1b2c3d4-..."

Step 2   LoadMissionWaypoints
           DB query → 3 waypoints loaded into blackboard

Step 3   StartMolaSlam
           rclpy service call → /mola_runtime_param_set (via zenoh bridge)
           RUNNING until future.done() → SUCCESS

Step 4   PublishInitialPose
           rclpy publisher → /initialpose (PoseWithCovarianceStamped)

Step 5   MQTT status published
           topic: robot/robot_01/status/mission  {"status": "active", ...}

── Waypoint 1 (walking) ──────────────────────────────────────────
Step 6   SetGaitPattern
           rclpy service call → /set_gait (AddTwoInts a=1 b=0)

Step 7   NavigateToWaypoint
           rclpy publisher → /goal_pose
           Polls /robot_pose until distance < 0.5 m

Step 8   MQTT status published → waypoint reached

── Waypoint 2 (run)   gait=2   goal=(5.0, 3.0, 0.0) ─────────────
── Waypoint 3 (climb) gait=3   goal=(8.0,-1.0, 0.0) ─────────────

Step 9   StopMolaSlam
           rclpy service call → /mola_runtime_param_set active: false

Step 10  MQTT status → mission completed
```

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `bt_main` fails to start | postgres/mosquitto not healthy yet | Wait 30s; `docker compose ps` to check health |
| `ros2 service list` empty | Zenoh bridge not connected | Check `nc -zv 192.168.8.181 7447` from host; verify backend bridge is running |
| MOLA service call stuck RUNNING | Service not responding on backend | Manually test: `docker exec bt_main bash -c "source /opt/ros/humble/setup.bash && ros2 service call /mola_runtime_param_set ..."` |
| `ModuleNotFoundError: mola_msgs` | mola_msgs build failed in image | `docker compose logs robot-bt` during build to see colcon output |
| DB connection refused | postgres not healthy | `docker compose ps bt_postgres` — if unhealthy, check `DB_PASSWORD` in `.env` |
| MQTT commands not received | Mosquitto not running | `docker compose ps bt_mosquitto`; `docker logs bt_mosquitto` |
| Waypoint never reached | `/robot_pose` not published | Check backend is publishing pose; adjust `waypoint_tolerance_m` in `config/default.yaml` |
| Port 1883 already in use | Host mosquitto running | Stop host service: `sudo systemctl stop mosquitto` |

---

## Manual / Bare-Metal Setup (Reference)

The sections below document how to install everything directly on a host Ubuntu 22.04
machine without Docker. Use this if you cannot run Docker on the BT computer.

---

### Part 1 — BT Computer: System Installation

#### 1.1  Install ROS2 Humble

```bash
sudo apt update && sudo apt install -y locales
sudo locale-gen en_US en_US.UTF-8
sudo update-locale LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8
export LANG=en_US.UTF-8

sudo apt install -y software-properties-common curl
sudo add-apt-repository universe
curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key \
  -o /usr/share/keyrings/ros-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) \
  signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] \
  http://packages.ros.org/ros2/ubuntu \
  $(. /etc/os-release && echo $UBUNTU_CODENAME) main" \
  | sudo tee /etc/apt/sources.list.d/ros2.list > /dev/null

sudo apt update
sudo apt install -y ros-humble-desktop python3-colcon-common-extensions
```

#### 1.2  Install ROS2 message packages

```bash
sudo apt install -y \
  ros-humble-rclpy \
  ros-humble-geometry-msgs \
  ros-humble-std-srvs \
  ros-humble-example-interfaces
```

#### 1.3  Install mola_msgs

Ask the backend developer for the exact `mola_msgs` package they use.

Binary (preferred):
```bash
sudo apt install -y ros-humble-mola-msgs
```

Source (fallback):
```bash
source /opt/ros/humble/setup.bash
mkdir -p ~/ros2_ws/src && cd ~/ros2_ws/src
git clone https://github.com/MOLAorg/mola_msgs.git
cd ~/ros2_ws
colcon build --packages-select mola_msgs
source ~/ros2_ws/install/setup.bash
```

#### 1.4  Install zenoh-bridge-ros2dds

```bash
sudo apt install -y ros-humble-zenoh-bridge-ros2dds
source /opt/ros/humble/setup.bash
zenoh-bridge-ros2dds --help | head -5
```

#### 1.5  Install PostgreSQL

```bash
sudo apt install -y postgresql postgresql-contrib
sudo systemctl enable postgresql
sudo systemctl start postgresql
```

#### 1.6  Install Mosquitto

```bash
sudo apt install -y mosquitto mosquitto-clients
sudo systemctl enable mosquitto
sudo systemctl start mosquitto
```

#### 1.7  Install Python dependencies

```bash
cd /home/odilj/Documents/BT_ws
source /opt/ros/humble/setup.bash
pip install -e .
```

---

### Part 2 — Database Setup

```bash
sudo -u postgres psql <<EOF
CREATE USER robot WITH PASSWORD 'changeme';
CREATE DATABASE robot_bt OWNER robot;
\q
EOF

psql -U robot -h localhost -d robot_bt \
  -f /home/odilj/Documents/BT_ws/sql/schema.sql
```

---

### Part 3 — Connect to the Backend via Zenoh Bridge

```bash
# Verify connectivity first
ping -c 3 192.168.8.181
nc -zv 192.168.8.181 7447

# Start bridge (keep this terminal open)
source /opt/ros/humble/setup.bash
zenoh-bridge-ros2dds -e tcp/192.168.8.181:7447

# In a new terminal — verify services are visible
source /opt/ros/humble/setup.bash
ros2 service list
# Should show: /mola_runtime_param_set  /dlio/start  /dlio/stop  /set_gait
```

---

### Part 4 — Configure and Launch

```bash
cd /home/odilj/Documents/BT_ws
cp .env.example .env
# Edit .env: set DB_HOST=localhost, MQTT_HOST=localhost, ROBOT_ID, DB_PASSWORD

export $(cat .env | xargs)
robot-bt config/default.yaml
```
