# Waypoint Management System Update — Summary

## Overview

The waypoint management system has been completely refactored to use semantic ID formats and simplified position handling (x, y, z only, no orientation).

## Changes Summary

### 1. Database Schema Changes

**Mission Table (`missions`)**:
- **Old**: `id` as UUID
- **New**: `id` as VARCHAR(32) with format `Mis[LOCATION][XXXX]`
- **Added**: `location` VARCHAR(32) column

**Waypoint Table (`waypoints`)**:
- **Old**: `id` as UUID
- **New**: `id` as VARCHAR(32) with format `Way[FLOOR]XXX`
- **Old**: `mission_id` as UUID
- **New**: `mission_id` as VARCHAR(32)
- **Removed**: `ori_x`, `ori_y`, `ori_z`, `ori_w` columns (orientation)

See `DATABASE_MIGRATION.md` for detailed migration steps.

### 2. Code Changes

#### Database Models (`robot_bt/db/models.py`)

```python
# Mission class
- id: Mapped[uuid.UUID]                    # OLD
+ id: Mapped[str] (VARCHAR(32))            # NEW
+ location: Mapped[str] (VARCHAR(32))      # NEW

# Waypoint class
- id: Mapped[uuid.UUID]                    # OLD
+ id: Mapped[str] (VARCHAR(32))            # NEW
- mission_id: Mapped[uuid.UUID]            # OLD
+ mission_id: Mapped[str] (VARCHAR(32))    # NEW
- ori_x, ori_y, ori_z, ori_w columns       # REMOVED
```

#### Database Queries (`robot_bt/db/queries.py`)

```python
# get_mission_waypoints() now returns:
{
    "id": "Way01042",          # NEW: waypoint ID
    "index": 0,                # sequence order
    "label": "checkpoint_a",
    "frame_id": "map",
    "x": 5.25,                 # CHANGED: direct position (no position dict)
    "y": 3.50,
    "z": 0.0,
    "gait": 1
    # REMOVED: "orientation" dict
}

# Removed uuid.UUID conversions — all mission_ids are strings now
```

#### ROS2 Bridge (`robot_bt/comms/ros2_bridge.py`)

```python
# New method for publishing goal points (x, y, z only)
+ publish_goal_point(*, frame_id: str, x: float, y: float, z: float) -> None
  Publishes geometry_msgs/msg/PointStamped to /goal_point

# New publisher
+ goal_point_pub: Publisher[PointStamped]  # Publishes to /goal_point
```

#### Navigation Tree (`robot_bt/tree/navigation.py`)

**NavigateToWaypoint class**:
```python
# OLD: Accessed position as dict
pos = wp["position"]
ori = wp["orientation"]
bridge.publish_goal_pose(
    pos_x=pos["x"], pos_y=pos["y"], pos_z=pos["z"],
    ori_x=ori.get("x"), ori_y=ori.get("y"), 
    ori_z=ori.get("z"), ori_w=ori.get("w")
)

# NEW: Direct position access, only x, y, z
self._target = (wp["x"], wp["y"], wp["z"])
bridge.publish_goal_point(
    frame_id=wp.get("frame_id", "map"),
    x=wp["x"], y=wp["y"], z=wp["z"]
)
```

**ReportWaypointDone class**:
```python
# NEW: Include waypoint_id in status
WaypointStatus(
    mission_id=mission_id,
    waypoint_index=index,
    + waypoint_id=wp.get("id"),  # NEW
    label=wp.get("label"),
    status="reached",
    gait=wp.get("gait", 1),
)
```

#### MQTT Messages (`robot_bt/schemas/mqtt_messages.py`)

```python
class WaypointStatus(BaseModel):
    mission_id: str
    waypoint_index: int
    + waypoint_id: str | None = None      # NEW
    label: str | None = None
    status: str
    gait: int = 1
    timestamp: datetime
```

### 3. Topic Changes

**Old Navigation Topic**:
- Topic: `/goal_pose`
- Message Type: `geometry_msgs/msg/PoseStamped`
- Data: x, y, z position + x, y, z, w orientation

**New Navigation Topic**:
- Topic: `/goal_point`
- Message Type: `geometry_msgs/msg/PointStamped`
- Data: x, y, z position only (no orientation)

### 4. Documentation Updates

**New Documents**:
- `WAYPOINT_MANAGEMENT.md` — Complete waypoint system guide
- `DATABASE_MIGRATION.md` — Step-by-step migration instructions
- `WAYPOINT_UPDATE_SUMMARY.md` — This file

**Updated Documents**:
- `MQTT_TOPICS.md` — ID format conventions, /goal_point topic
- `pipeline.md` — Mission/waypoint ID examples, /goal_point flow

### 5. ID Format Conventions

**Mission IDs** (`Mis[LOCATION][XXXX]`):
- Prefix: `Mis`
- Location: 4-letter code (ENTC, HALL, ROOM, etc.)
- Sequence: 4-digit zero-padded number (0001-9999)
- Examples: `MisENTC0001`, `MisHALL0042`, `MisROOM0003`

**Waypoint IDs** (`Way[FLOOR]XXX`):
- Prefix: `Way`
- Floor: 2-digit zero-padded number (01-99)
- Sequence: 3-digit zero-padded number (001-999)
- Examples: `Way01001`, `Way02042`, `Way03001`

## Migration Path

### For Existing Deployments

1. **Backup Database**:
   ```bash
   pg_dump robot_bt > robot_bt_backup_$(date +%Y%m%d_%H%M%S).sql
   ```

2. **Run Migration SQL**:
   See `DATABASE_MIGRATION.md` for complete SQL script

3. **Verify Migration**:
   ```bash
   psql robot_bt -c "SELECT id, name, location FROM missions LIMIT 5;"
   psql robot_bt -c "SELECT id, mission_id, pos_x, pos_y FROM waypoints LIMIT 5;"
   ```

4. **Test Navigation**:
   ```bash
   mosquitto_pub -h localhost -t robot/robot_01/cmd/mission/launch -m '{"mission_id": "MisENTC0001"}'
   ros2 topic echo /goal_point
   ```

### For New Deployments

1. Create database with new schema automatically via `alembic` or manual SQL
2. Use new ID formats when creating missions/waypoints
3. All code automatically compatible with new format

## API Changes for Users

### MQTT Command Format (Unchanged)
```json
{
  "mission_id": "MisENTC0001"
}
```

### MQTT Status Format (Updated)
```json
{
  "mission_id": "MisENTC0001",
  "status": "active",
  "waypoint_index": 1,
  "waypoint_id": "Way01002",
  "total_waypoints": 5,
  "timestamp": "2026-04-24T12:30:45.123456+00:00"
}
```

### Creating Missions (New Format)

**SQL**:
```sql
INSERT INTO missions (id, name, location, description, status)
VALUES ('MisENTC0001', 'Main Hall', 'ENTC', 'Main hall mapping', 'created');

INSERT INTO waypoints (id, mission_id, sequence_order, pos_x, pos_y, pos_z, gait)
VALUES
  ('Way01001', 'MisENTC0001', 0, 0.0, 0.0, 0.0, 1),
  ('Way01002', 'MisENTC0001', 1, 5.0, 2.5, 0.0, 1);
```

**Python ORM**:
```python
from robot_bt.db.models import Mission, Waypoint
from robot_bt.db.session import SessionLocal

db = SessionLocal()
mission = Mission(
    id='MisENTC0001',
    name='Main Hall',
    location='ENTC',
    status='created'
)
db.add(mission)

waypoint = Waypoint(
    id='Way01001',
    mission_id='MisENTC0001',
    sequence_order=0,
    pos_x=0.0, pos_y=0.0, pos_z=0.0,
    gait=1
)
db.add(waypoint)
db.commit()
```

## Benefits of Changes

1. **Human-Readable IDs**: Easy to identify missions by location and sequence
2. **Simplified Navigation**: Only x, y, z positions needed for goal point publishing
3. **Database Efficiency**: String IDs are more searchable and reportable
4. **ROS2 Alignment**: /goal_point as PointStamped is cleaner for point-based navigation
5. **Clearer Waypoint Tracking**: Includes waypoint_id in all status messages

## Backward Compatibility

⚠️ **Breaking Changes**: This update is NOT backward compatible with existing UUID-based missions/waypoints.

Existing data must be migrated using the provided SQL migration script in `DATABASE_MIGRATION.md`.

## Testing Checklist

- [ ] Database migrated successfully
- [ ] All missions have valid location codes
- [ ] All waypoints load with new ID format
- [ ] `/goal_point` topic receives PointStamped messages
- [ ] Waypoint status includes waypoint_id
- [ ] Mission launch works with new ID format
- [ ] Waypoint navigation completes successfully
- [ ] Event logs record waypoint_id correctly

## Support

For detailed information, refer to:
- `WAYPOINT_MANAGEMENT.md` — Complete waypoint system documentation
- `DATABASE_MIGRATION.md` — Database migration procedures
- `MQTT_TOPICS.md` — MQTT command/status reference
- `pipeline.md` — System architecture and flows
