# Waypoint Management Guide

## Overview

The robot-bt system uses a structured waypoint management system with clear ID formats and simplified position handling (x, y, z only).

## ID Formats

### Mission IDs: `Mis[LOCATION][XXXX]`

**Structure**:
- `Mis` — Fixed prefix
- `[LOCATION]` — 4-letter location code (uppercase)
- `[XXXX]` — 4-digit zero-padded sequence number

**Examples**:
- `MisENTC0001` — ENTC building, mission 1
- `MisHALL0042` — Hallway location, mission 42
- `MisROOM0003` — Room location, mission 3
- `MisLOB20015` — Lobby 2nd floor, mission 15

**Location Code Reference**:
- `ENTC` = Main entrance
- `HALL` = Hallway/corridor
- `ROOM` = Room area
- `LOBB` = Lobby (use with floor number)
- `STAIR` = Stairwell (5 chars, exception)
- `EXT` = External/outdoor areas
- `LAB` = Laboratory areas
- Custom codes possible (max 4 chars)

### Waypoint IDs: `Way[FLOOR]XXX`

**Structure**:
- `Way` — Fixed prefix
- `[FLOOR]` — 2-digit zero-padded floor number (01-99)
- `XXX` — 3-digit zero-padded sequence number (001-999)

**Examples**:
- `Way01001` — Floor 1, waypoint 1
- `Way02042` — Floor 2, waypoint 42
- `Way03001` — Floor 3, waypoint 1
- `Way10999` — Floor 10, waypoint 999

**Floor Number Interpretation**:
- `01` = Ground floor / 1st floor
- `02` = 2nd floor
- `B1` or `00` = Basement / -1 level (depends on convention)
- Can represent logical levels in multi-level buildings

## Waypoint Structure

Each waypoint is stored in the database with the following fields:

```python
{
    "id": "Way01042",          # Unique within mission
    "index": 3,                # Sequence order (0-based)
    "label": "checkpoint_a",   # Human-readable name (optional)
    "frame_id": "map",         # ROS2 frame reference
    "x": 5.25,                 # Position X (meters)
    "y": 3.50,                 # Position Y (meters)
    "z": 0.0,                  # Position Z (meters)
    "gait": 1,                 # Gait pattern (1-4)
    "type": "asset",           # Waypoint type (asset | terrain)
    "inspection": "fire_extinguisher",  # Inspection task (optional)
}
```

### Position Handling

**Key Points**:
- Only **x, y, z** positions are stored (no orientation/quaternion)
- Published to ROS2 `/goal_point` topic as `geometry_msgs/msg/PointStamped`
- Robot's local planning determines orientation based on movement

**ROS2 Topic Message**:
```
geometry_msgs/msg/PointStamped
├── header
│   ├── stamp (current time)
│   └── frame_id (default "map")
└── point
    ├── x (waypoint x position)
    ├── y (waypoint y position)
    └── z (waypoint z position)
```

### Gait Pattern

The `gait` field (1-4) is passed to `/set_gait` service before navigating each waypoint:

- `gait=1` — Default/normal gait
- `gait=2` — Slower/more careful gait
- `gait=3` — Faster gait
- `gait=4` — Special/custom gait

Each mission segment can specify different gaits for different waypoints.

### Waypoint Type

The `type` field classifies the waypoint's purpose:

- `terrain` — Pure navigation waypoint (no inspection task)
- `asset` — Point of interest requiring inspection/verification

Used to determine robot behavior and follow-up actions at each waypoint.

### Inspection Field

The `inspection` field specifies what should be inspected at asset-type waypoints:

**Common Values**:
- `fire_extinguisher` — Fire safety equipment
- `gauge` — Pressure or monitoring gauge
- `door` — Door or access point
- `sensor` — Sensor installation/check
- `valve` — Valve inspection
- `weld` — Weld inspection
- `corrosion` — Corrosion check
- `structural` — Structural inspection

**Format**: Free-form string (up to 128 characters)

**Usage**:
- For `type=terrain` waypoints: `inspection` is NULL/optional
- For `type=asset` waypoints: `inspection` specifies the task (recommended)

Example mission mix:
```
Way01001: terrain, inspection=NULL      # Pure navigation
Way01002: asset, inspection=gauge       # Inspect pressure gauge
Way01003: asset, inspection=door        # Check door access
Way01004: terrain, inspection=NULL      # Navigate to next area
```

## Database Schema

### Missions Table

```sql
CREATE TABLE missions (
    id VARCHAR(32) PRIMARY KEY,           -- Mis[LOCATION][XXXX]
    name VARCHAR(255) NOT NULL,           -- Human-readable name
    location VARCHAR(32) NOT NULL,        -- Location code (ENTC, HALL, etc.)
    description TEXT,                     -- Mission description
    status VARCHAR(32) DEFAULT 'created', -- created|active|completed|failed
    created_at TIMESTAMP WITH TIME ZONE,
    updated_at TIMESTAMP WITH TIME ZONE
);
```

### Waypoints Table

```sql
CREATE TABLE waypoints (
    id VARCHAR(32) PRIMARY KEY,                    -- Way[FLOOR]XXX
    mission_id VARCHAR(32) NOT NULL,               -- Foreign key to missions
    sequence_order INTEGER NOT NULL,               -- 0-based index
    label VARCHAR(128),                            -- Optional checkpoint name
    pos_x DOUBLE PRECISION NOT NULL,               -- X position (meters)
    pos_y DOUBLE PRECISION NOT NULL,               -- Y position (meters)
    pos_z DOUBLE PRECISION NOT NULL DEFAULT 0.0,   -- Z position (meters)
    gait INTEGER DEFAULT 1 CHECK (gait BETWEEN 1 AND 4),
    waypoint_type VARCHAR(16) DEFAULT 'terrain' CHECK (waypoint_type IN ('asset', 'terrain')),
    inspection VARCHAR(128),                       -- Inspection task (asset only)
    frame_id VARCHAR(64) DEFAULT 'map',
    created_at TIMESTAMP WITH TIME ZONE,
    
    FOREIGN KEY (mission_id) REFERENCES missions(id) ON DELETE CASCADE,
    UNIQUE (mission_id, sequence_order)
);
```

## Creating Missions and Waypoints

### Method 1: Direct SQL

```sql
-- Create a mission
INSERT INTO missions (id, name, location, description, status)
VALUES ('MisENTC0001', 'Main Hall Inspection', 'ENTC', 'Autonomous inspection run', 'created');

-- Add waypoints (mix of terrain and asset waypoints)
INSERT INTO waypoints (id, mission_id, sequence_order, label, pos_x, pos_y, pos_z, gait, waypoint_type, inspection, frame_id)
VALUES
  ('Way01001', 'MisENTC0001', 0, 'Start Point', 0.0, 0.0, 0.0, 1, 'terrain', NULL, 'map'),
  ('Way01002', 'MisENTC0001', 1, 'Fire Extinguisher', 5.0, 2.5, 0.0, 1, 'asset', 'fire_extinguisher', 'map'),
  ('Way01003', 'MisENTC0001', 2, 'Pressure Gauge', 10.0, 5.0, 0.0, 2, 'asset', 'gauge', 'map'),
  ('Way01004', 'MisENTC0001', 3, 'End Point', 12.0, 0.0, 0.0, 1, 'terrain', NULL, 'map');
```

### Method 2: Python ORM

```python
from robot_bt.db.models import Mission, Waypoint
from robot_bt.db.session import SessionLocal

db = SessionLocal()

# Create mission
mission = Mission(
    id='MisENTC0001',
    name='Main Hall Inspection',
    location='ENTC',
    description='Autonomous inspection run',
    status='created'
)
db.add(mission)

# Create waypoints (terrain and asset mix)
waypoints = [
    Waypoint(
        id='Way01001',
        mission_id='MisENTC0001',
        sequence_order=0,
        label='Start Point',
        pos_x=0.0, pos_y=0.0, pos_z=0.0,
        gait=1,
        waypoint_type='terrain',
        inspection=None,
        frame_id='map'
    ),
    Waypoint(
        id='Way01002',
        mission_id='MisENTC0001',
        sequence_order=1,
        label='Fire Extinguisher',
        pos_x=5.0, pos_y=2.5, pos_z=0.0,
        gait=1,
        waypoint_type='asset',
        inspection='fire_extinguisher',
        frame_id='map'
    ),
    Waypoint(
        id='Way01003',
        mission_id='MisENTC0001',
        sequence_order=2,
        label='Pressure Gauge',
        pos_x=10.0, pos_y=5.0, pos_z=0.0,
        gait=2,
        waypoint_type='asset',
        inspection='gauge',
        frame_id='map'
    ),
]

for wp in waypoints:
    db.add(wp)

db.commit()
db.close()
```

## Launching Missions

### MQTT Command

```bash
mosquitto_pub -h localhost \
  -t robot/robot_01/cmd/mission/launch \
  -m '{"mission_id": "MisENTC0001"}'
```

### ROS2 Service Call (Alternative)

```bash
ros2 service call /robot_mission_launch \
  robot_bt/srv/LaunchMission \
  "{mission_id: 'MisENTC0001'}"
```

## Navigation Flow

1. **Load Waypoints**: Query all waypoints for mission, ordered by `sequence_order`
2. **Start MOLA SLAM**: Activate LIDAR odometry on backend
3. **Publish Initial Pose**: Set robot's starting position
4. **Loop Through Waypoints**:
   - Call `/set_gait` service with waypoint's gait value
   - Publish waypoint x, y, z to `/goal_point` topic
   - Poll `/robot_pose` until distance to waypoint ≤ tolerance
   - Publish waypoint status with waypoint_id to MQTT
5. **Stop MOLA SLAM**: Deactivate LIDAR odometry
6. **Report Completion**: Publish mission=completed status

## Waypoint Status Updates

Each waypoint completion publishes:

```json
{
  "mission_id": "MisENTC0001",
  "waypoint_index": 1,
  "waypoint_id": "Way01002",
  "label": "Fire Extinguisher",
  "waypoint_type": "asset",
  "inspection": "fire_extinguisher",
  "status": "reached",
  "gait": 1,
  "timestamp": "2026-04-24T12:30:45.123456+00:00"
}
```

Topic: `robot/{robot_id}/status/waypoint`

The `waypoint_type` and `inspection` fields allow downstream systems to:
- Identify asset inspection points automatically
- Trigger secondary actions (e.g., image capture, sensor reading)
- Generate inspection reports by type
- Log task completion for auditing

## Configuration

Default configuration (in `config/default.yaml`):

```yaml
navigation:
  waypoint_tolerance_m: 0.5      # Distance threshold to consider waypoint reached
  waypoint_timeout_s: 300.0      # Max time per waypoint (5 minutes)
  
ros2:
  topics:
    goal_point: /goal_point       # PointStamped messages (x, y, z only)
    robot_pose: /robot_pose       # PoseStamped from odometry
    initial_pose: /initialpose    # Starting position
    
initial_pose:
  position:
    x: 0.0
    y: 0.0
    z: 0.0
  orientation:
    x: 0.0
    y: 0.0
    z: 0.0
    w: 1.0
```

## Best Practices

1. **ID Generation**:
   - Use consistent location codes across all missions
   - Increment mission numbers sequentially
   - Restart waypoint numbering for each mission (Way01001, Way01002, etc.)

2. **Waypoint Placement**:
   - Plan waypoints for robot's autonomous capabilities
   - Use `z=0.0` for flat ground navigation
   - Test waypoint distances with actual platform
   - Place asset waypoints within robot's sensor range

3. **Waypoint Type Selection**:
   - Use `terrain` for pure navigation waypoints (connecting assets)
   - Use `asset` for waypoints requiring inspection/action
   - Clear distinction helps automate inspection workflows

4. **Inspection Field**:
   - Keep inspection values consistent across missions
   - Use standardized names (see Common Values list)
   - Leave NULL for terrain waypoints
   - Document custom inspection types in mission description

5. **Gait Selection**:
   - Use gait=1 for normal speed navigation
   - Use gait=2 in tight spaces or near assets (precision)
   - Use gait=3 for open areas allowing higher speed
   - Use gait=4 for special terrain/conditions
   - Consider slower gait (2) when approaching asset waypoints

6. **Labels**:
   - Use descriptive labels (e.g., "Fire Extinguisher #1", "Gauge Room 201")
   - Include asset type in label for clarity
   - Include landmarks or reference points
   - Helps in logs and debugging

7. **Frame References**:
   - Always use `frame_id="map"` for absolute coordinates
   - Ensure coordinates match your SLAM/mapping system

## Troubleshooting

### Waypoints Not Loading

```bash
# Check database connection
psql robot_bt -c "SELECT * FROM missions WHERE id='MisENTC0001';"

# Check tree logs
ros2 launch robot_bt robot_bt.launch.py
# Look for "Loaded N waypoints" message
```

### Waypoint Not Reached (Timeout)

1. Check waypoint tolerance in config
2. Verify waypoint coordinates match actual robot positions
3. Check `/robot_pose` topic is publishing
4. Verify `/goal_point` messages are correct

```bash
ros2 topic echo /robot_pose
ros2 topic echo /goal_point
```

### Gait Not Applied

1. Verify `/set_gait` service is available
2. Check gait value is 1-4
3. Monitor service calls in logs

## Migration from Old Format

See `DATABASE_MIGRATION.md` for step-by-step migration from UUID-based IDs to the new format.
