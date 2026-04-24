# MQTT Topics Reference

Complete guide to all MQTT topics for the robot-bt system. All topics use the base pattern:
- Commands: `robot/{robot_id}/cmd/{command}`
- Status: `robot/{robot_id}/status/{status_type}`

Default `robot_id`: `robot_01` (configured in `config/default.yaml`)

---

## ID Format Conventions

### Mission IDs
Format: `Mis[LOCATION][XXXX]`
- `[LOCATION]` = 4-letter location code (e.g., ENTC, HALL, ROOM)
- `[XXXX]` = 4-digit sequence number (0001-9999)
- Examples: `MisENTC0001`, `MisHALL0042`, `MisROOM0003`

### Waypoint IDs
Format: `Way[FLOOR]XXX`
- `[FLOOR]` = 2-digit floor number (e.g., 01, 02, 03)
- `XXX` = 3-digit sequence number (001-999)
- Examples: `Way01001`, `Way02015`, `Way03042`
- Each waypoint ID is unique within its mission and maps to mission via foreign key

## Command Topics (Incoming)

Commands are published to the broker and received by the MQTT client. Each command updates the behavior tree's blackboard and triggers the corresponding subtree.

### Mapping Commands

#### `robot/{robot_id}/cmd/mapping/start`

**Description**: Start a mapping session (DLIO recording).

**Payload**: Empty JSON object
```json
{}
```

**Blackboard Effect**:
- `mapping/requested` → `True`
- Triggers Mapping subtree to begin

**Flow**:
1. Starts DLIO SLAM via `/dlio/start` service
2. Begins rosbag recording
3. Waits for `mapping/end_requested` signal

**Example**:
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mapping/start -m '{}'
```

---

#### `robot/{robot_id}/cmd/mapping/end`

**Description**: End the current mapping session (stop recording, proceed to map generation).

**Payload**: Empty JSON object
```json
{}
```

**Blackboard Effect**:
- `mapping/end_requested` → `True`
- Stops rosbag recording
- Advances to map generation phase

**Example**:
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mapping/end -m '{}'
```

---

#### `robot/{robot_id}/cmd/mapping/abort`

**Description**: Abort the mapping session immediately and return to idle.

**Payload**: Empty JSON object
```json
{}
```

**Blackboard Effect**:
- `mapping/abort_requested` → `True`
- Any service-calling node (StartDLIO, StopDLIO, etc.) detects this flag and fails
- Mapping sequence collapses, tree returns to Idle

**Example**:
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mapping/abort -m '{}'
```

---

#### `robot/{robot_id}/cmd/mapping/generate`

**Description**: Trigger map generation after recording is complete.

**Payload**: JSON object with optional session ID
```json
{"session_id": null}
```

**Blackboard Effect**:
- `mapping/generate_requested` → `True`
- Triggers map generation action

**Example**:
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mapping/generate -m '{"session_id": null}'
```

---

### Navigation Commands

#### `robot/{robot_id}/cmd/mission/launch`

**Description**: Start autonomous navigation for a mission.

**Payload**: JSON object with mission ID (format: `Mis[LOCATION][XXXX]`)
```json
{"mission_id": "MisENTC0001"}
```

**Blackboard Effect**:
- `mission/requested` → `True`
- `mission/id` → `"MisENTC0001"`
- Triggers Navigation subtree to begin

**Flow**:
1. Loads waypoints from database for the given mission_id
2. Activates MOLA SLAM via `/mola_runtime_param_set` service
3. Publishes initial pose
4. Loops through each waypoint:
   - Sets gait pattern via `/set_gait` service
   - Publishes goal point (x, y, z only) to `/goal_point` as `geometry_msgs/msg/PointStamped`
   - Polls `/robot_pose` until waypoint reached or timeout
5. Stops MOLA SLAM
6. Reports mission complete

**Example**:
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mission/launch -m '{"mission_id": "MisENTC0001"}'
```

---

#### `robot/{robot_id}/cmd/mission/abort`

**Description**: Abort the current mission and return to idle.

**Payload**: Empty JSON object
```json
{}
```

**Blackboard Effect**:
- `mission/abort_requested` → `True`
- Any service-calling node (StartMOLA, SetGait, etc.) detects this flag and fails
- Navigation sequence collapses, tree returns to Idle

**Example**:
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mission/abort -m '{}'
```

---

### System Commands

#### `robot/{robot_id}/cmd/system/estop`

**Description**: Emergency stop (reserved for future use).

**Payload**: Empty JSON object
```json
{}
```

**Blackboard Effect**:
- `system/estop` → `True`
- Currently not integrated into tree; reserved for future guard implementation

**Example**:
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/system/estop -m '{}'
```

---

## Status Topics (Outgoing)

Status messages are published by the tree after executing commands. Each status publication is logged to the PostgreSQL database before broadcasting.

### Mission Status

#### `robot/{robot_id}/status/mission`

**Description**: Mission lifecycle status (active, completed, aborted, failed).

**Payload**: JSON object
```json
{
  "mission_id": "MisENTC0001",
  "status": "active",
  "waypoint_index": 0,
  "total_waypoints": 5,
  "timestamp": "2026-04-24T12:00:00+00:00"
}
```

**Status Values**:
- `active` — Mission has started, currently navigating waypoints
- `completed` — All waypoints reached, mission finished successfully
- `aborted` — User requested abort via `mission/abort` command
- `failed` — Mission failed (e.g., waypoint timeout, service unavailable)

**Published On**:
- Mission activation (active)
- Each waypoint completion (active + updated waypoint_index)
- Mission completion or abort

---

### Waypoint Status

#### `robot/{robot_id}/status/waypoint`

**Description**: Per-waypoint progress during mission execution.

**Payload**: JSON object
```json
{
  "mission_id": "MisENTC0001",
  "waypoint_index": 3,
  "waypoint_id": "Way03042",
  "label": "Fire Extinguisher #2",
  "waypoint_type": "asset",
  "inspection": "fire_extinguisher",
  "status": "reached",
  "gait": 1,
  "timestamp": "2026-04-24T12:00:15+00:00"
}
```

**Status Values**:
- `navigating` — Robot is traveling to this waypoint
- `reached` — Waypoint reached (within `waypoint_tolerance_m`)
- `failed` — Waypoint navigation failed (timeout or abort)

**Published On**:
- Each waypoint reached

---

### Mapping Status

#### `robot/{robot_id}/status/mapping`

**Description**: Mapping session lifecycle status.

**Payload**: JSON object
```json
{
  "status": "recording",
  "session_id": "session-uuid",
  "timestamp": "2026-04-24T12:00:00+00:00"
}
```

**Status Values**:
- `recording` — DLIO and rosbag recording active
- `generating` — Generating map from recorded data
- `completed` — Mapping session finished successfully
- `aborted` — User requested abort via `mapping/abort` command
- `failed` — Mapping failed (e.g., DLIO service unavailable)

**Published On**:
- Recording started
- Map generation started
- Mapping completion or abort

---

## Mosquitto Testing Commands

**Subscribe to all status topics:**
```bash
mosquitto_sub -h localhost -t 'robot/+/status/#'
```

**Subscribe to specific mission status:**
```bash
mosquitto_sub -h localhost -t 'robot/robot_01/status/mission'
```

**Start a mapping session:**
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mapping/start -m '{}'
```

**Launch a mission:**
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mission/launch -m '{"mission_id": "my-mission"}'
```

**Abort mapping:**
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mapping/abort -m '{}'
```

**Abort mission:**
```bash
mosquitto_pub -h localhost -t robot/robot_01/cmd/mission/abort -m '{}'
```

---

## Broker Configuration

**Default Settings** (from `config/default.yaml`):
- Host: `localhost`
- Port: `1883`
- Username: (empty)
- Password: (empty)
- Keepalive: 60 seconds

**MQTT Broker**: Mosquitto running at `localhost:1883`

To start Mosquitto:
```bash
mosquitto -c mosquitto/mosquitto.conf
```

---

## Database Logging

Every status message published is automatically logged to the PostgreSQL `event_logs` table with:
- Timestamp
- Robot ID
- Status type (mission, waypoint, mapping)
- Status value
- Additional payload fields

This ensures a complete audit trail even if MQTT subscribers miss messages.

---

## Blackboard Keys (Reference)

These are the internal blackboard flags updated by MQTT commands:

**Mapping**:
- `mapping/requested` — Set by `cmd/mapping/start`
- `mapping/end_requested` — Set by `cmd/mapping/end`
- `mapping/abort_requested` — Set by `cmd/mapping/abort`
- `mapping/generate_requested` — Set by `cmd/mapping/generate`
- `mapping/session_id` — UUID of current mapping session

**Navigation**:
- `mission/requested` — Set by `cmd/mission/launch`
- `mission/abort_requested` — Set by `cmd/mission/abort`
- `mission/id` — UUID from launch command
- `mission/waypoints` — List loaded from database
- `mission/current_wp_index` — Index of waypoint being navigated
- `mission/current_waypoint` — Current waypoint object
- `mission/total_waypoints` — Count of waypoints

**System**:
- `system/estop` — Set by `cmd/system/estop` (reserved)
