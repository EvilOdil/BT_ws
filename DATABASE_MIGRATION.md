# Database Migration Guide

## Schema Changes

This document describes the waypoint management system updates that require database schema migration.

### Key Changes

1. **Mission IDs**: Changed from UUID to string format `Mis[LOCATION][XXXX]`
   - Example: `MisENTC0001` (ENTC location, mission 0001)
   - Location codes: 4-letter location identifiers (ENTC, HALL, ROOM, etc.)
   - Sequence: 4-digit zero-padded number (0001-9999)

2. **Waypoint IDs**: Changed from UUID to string format `Way[FLOOR]XXX`
   - Example: `Way03042` (3rd floor, waypoint 042)
   - Floor: 2-digit zero-padded floor number (01-99)
   - Sequence: 3-digit zero-padded number (001-999)
   - Unique within each mission via foreign key relationship

3. **Waypoint Positions**: Removed orientation fields (ori_x, ori_y, ori_z, ori_w)
   - Only x, y, z positions are now stored
   - Positions published to `/goal_point` as `geometry_msgs/msg/PointStamped`
   - No orientation data is used for navigation

4. **Waypoint Type**: Added `waypoint_type` column (asset | terrain)
   - `asset` — Points of interest that need inspection/verification
   - `terrain` — Navigation waypoints without specific inspection tasks

5. **Inspection Field**: Added `inspection` column (string, nullable)
   - Examples: "fire_extinguisher", "gauge", "door", "sensor_mount", etc.
   - Used to specify what should be inspected at asset-type waypoints

6. **Mission Location Field**: Added `location` column to store location code separately

## Migration Steps

### Step 1: Backup Database

```bash
pg_dump robot_bt > robot_bt_backup_$(date +%Y%m%d_%H%M%S).sql
```

### Step 2: Update Schema

Create and run this migration SQL:

```sql
-- Add new string ID columns (temporary)
ALTER TABLE missions ADD COLUMN id_new VARCHAR(32);
ALTER TABLE waypoints ADD COLUMN id_new VARCHAR(32);
ALTER TABLE waypoints ADD COLUMN mission_id_new VARCHAR(32);

-- Add location column
ALTER TABLE missions ADD COLUMN location VARCHAR(32);

-- Populate location from mission name if needed (manual step - see below)
-- UPDATE missions SET location = 'ENTC' WHERE name LIKE '%entryway%';

-- Migrate mission data
UPDATE missions SET id_new = 'Mis' || UPPER(COALESCE(location, 'XXXX')) || LPAD(ROW_NUMBER() OVER (PARTITION BY location ORDER BY created_at)::text, 4, '0');

-- For waypoints: create mapping from old UUID IDs to new format
-- Assuming floor can be extracted from waypoint label or context
-- For this example, we'll use sequence order to generate floor numbers
UPDATE waypoints w
SET 
  id_new = 'Way' || LPAD((ROW_NUMBER() OVER (PARTITION BY mission_id ORDER BY sequence_order) / 100 + 1)::text, 2, '0') || LPAD((ROW_NUMBER() OVER (PARTITION BY mission_id ORDER BY sequence_order))::text, 3, '0'),
  mission_id_new = (SELECT id_new FROM missions m WHERE m.id = w.mission_id);

-- Drop foreign key constraint
ALTER TABLE waypoints DROP CONSTRAINT "waypoints_mission_id_fkey";

-- Drop old primary keys and constraints
ALTER TABLE missions DROP CONSTRAINT missions_pkey;
ALTER TABLE waypoints DROP CONSTRAINT waypoints_pkey;

-- Drop old ID columns
ALTER TABLE missions DROP COLUMN id;
ALTER TABLE waypoints DROP COLUMN id CASCADE;
ALTER TABLE waypoints DROP COLUMN mission_id;

-- Rename new columns to original names
ALTER TABLE missions RENAME COLUMN id_new TO id;
ALTER TABLE waypoints RENAME COLUMN id_new TO id;
ALTER TABLE waypoints RENAME COLUMN mission_id_new TO mission_id;

-- Add primary key constraints
ALTER TABLE missions ADD PRIMARY KEY (id);
ALTER TABLE waypoints ADD PRIMARY KEY (id);

-- Recreate foreign key constraint
ALTER TABLE waypoints ADD CONSTRAINT waypoints_mission_id_fkey 
  FOREIGN KEY (mission_id) REFERENCES missions(id) ON DELETE CASCADE;

-- Update EventLog foreign keys
ALTER TABLE event_logs DROP CONSTRAINT IF EXISTS "event_logs_mission_id_fkey";
ALTER TABLE event_logs ADD CONSTRAINT event_logs_mission_id_fkey 
  FOREIGN KEY (mission_id) REFERENCES missions(id) ON DELETE SET NULL;

-- Remove orientation columns from waypoints
ALTER TABLE waypoints DROP COLUMN ori_x;
ALTER TABLE waypoints DROP COLUMN ori_y;
ALTER TABLE waypoints DROP COLUMN ori_z;
ALTER TABLE waypoints DROP COLUMN ori_w;

-- Add new waypoint type and inspection columns
ALTER TABLE waypoints ADD COLUMN waypoint_type VARCHAR(16) DEFAULT 'terrain';
ALTER TABLE waypoints ADD COLUMN inspection VARCHAR(128);

-- Add constraints for waypoint_type
ALTER TABLE waypoints ADD CONSTRAINT valid_waypoint_type 
  CHECK (waypoint_type IN ('asset', 'terrain'));

-- Add unique constraint for (mission_id, sequence_order) if not exists
ALTER TABLE waypoints ADD CONSTRAINT waypoints_mission_id_sequence_order_key 
  UNIQUE (mission_id, sequence_order);
```

### Step 3: Create Sample Data

```sql
-- Example: Create a mission for ENTC location
INSERT INTO missions (id, name, location, description, status)
VALUES ('MisENTC0001', 'ENTC Inspection Run', 'ENTC', 'Asset inspection and mapping', 'created');

-- Example: Add waypoints to mission (with type and inspection fields)
INSERT INTO waypoints (id, mission_id, sequence_order, label, pos_x, pos_y, pos_z, gait, waypoint_type, inspection, frame_id)
VALUES
  ('Way01001', 'MisENTC0001', 0, 'Start Point', 0.0, 0.0, 0.0, 1, 'terrain', NULL, 'map'),
  ('Way01002', 'MisENTC0001', 1, 'Fire Extinguisher A', 5.0, 2.5, 0.0, 1, 'asset', 'fire_extinguisher', 'map'),
  ('Way01003', 'MisENTC0001', 2, 'Pressure Gauge', 10.0, 5.0, 0.0, 2, 'asset', 'gauge', 'map'),
  ('Way01004', 'MisENTC0001', 3, 'Door Sensor', 12.0, 0.0, 0.0, 1, 'asset', 'door', 'map');
```

### Step 4: Manual Location Mapping

If location codes are not automatically determinable from mission names, update them manually:

```sql
UPDATE missions SET location = 'ENTC' WHERE name LIKE '%entryway%';
UPDATE missions SET location = 'HALL' WHERE name LIKE '%hallway%';
UPDATE missions SET location = 'ROOM' WHERE name LIKE '%room%';
-- ... etc
```

### Step 5: Verify Migration

```sql
-- Check that all missions have location codes
SELECT * FROM missions WHERE location IS NULL;

-- Check waypoint ID format
SELECT id, mission_id FROM waypoints LIMIT 5;

-- Verify no orphaned records
SELECT COUNT(*) FROM waypoints WHERE mission_id NOT IN (SELECT id FROM missions);

-- Check that orientation columns are gone
\d waypoints
```

## Reverting Migration

If needed, revert to the backup:

```bash
psql robot_bt < robot_bt_backup_YYYYMMDD_HHMMSS.sql
```

## Application Changes Required

1. **ORM Models** (`robot_bt/db/models.py`):
   - Mission.id: changed to `String(32)` primary key
   - Mission.location: added new field
   - Waypoint.id: changed to `String(32)` primary key
   - Waypoint.mission_id: changed to `String(32)` foreign key
   - Waypoint: removed ori_x, ori_y, ori_z, ori_w columns

2. **Query Functions** (`robot_bt/db/queries.py`):
   - `get_mission_waypoints()`: returns simplified waypoint dict with only x, y, z
   - `update_mission_status()`: updated to use string mission_id
   - `log_event()`: updated to use string mission_id

3. **Navigation Tree** (`robot_bt/tree/navigation.py`):
   - `NavigateToWaypoint.initialise()`: updated to access waypoint x, y, z directly
   - `NavigateToWaypoint`: publishes to `/goal_point` (PointStamped) instead of `/goal_pose` (PoseStamped)

4. **ROS2 Bridge** (`robot_bt/comms/ros2_bridge.py`):
   - Added `publish_goal_point()` method
   - Added `goal_point_pub` publisher (PointStamped)

5. **Documentation** (`MQTT_TOPICS.md`):
   - Updated all mission/waypoint ID examples to use new format
   - Updated navigation flow to mention /goal_point topic

## Testing After Migration

1. **Create a test mission**:
   ```bash
   mosquitto_pub -h localhost -t robot/robot_01/cmd/mission/launch -m '{"mission_id": "MisENTC0001"}'
   ```

2. **Verify waypoint loading**:
   ```
   ros2 topic echo /goal_point
   ```
   Should show PointStamped messages with only x, y, z.

3. **Check logs**:
   ```bash
   ros2 launch robot_bt robot_bt.launch.py
   ```
   Verify that waypoints load correctly from database.

## Notes

- Mission IDs must follow the format `Mis[LOCATION][XXXX]` exactly
- Location codes are user-defined and should be consistent across your deployment
- Waypoint IDs should follow the format `Way[FLOOR]XXX` where FLOOR is 2-digit floor number
- The database schema enforces unique constraints at the ORM level; verify these after migration
