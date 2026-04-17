-- Robot BT database schema

CREATE TABLE missions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(255) NOT NULL,
    description     TEXT,
    status          VARCHAR(32) NOT NULL DEFAULT 'created',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON COLUMN missions.status IS 'created | active | completed | failed | aborted';

CREATE TABLE waypoints (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mission_id      UUID NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
    sequence_order  INTEGER NOT NULL,
    label           VARCHAR(128),
    pos_x           DOUBLE PRECISION NOT NULL,
    pos_y           DOUBLE PRECISION NOT NULL,
    pos_z           DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ori_x           DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ori_y           DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    ori_z           DOUBLE PRECISION NOT NULL,
    ori_w           DOUBLE PRECISION NOT NULL,
    gait            INTEGER NOT NULL DEFAULT 1 CHECK (gait BETWEEN 1 AND 4),
    frame_id        VARCHAR(64) NOT NULL DEFAULT 'map',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (mission_id, sequence_order)
);

COMMENT ON COLUMN waypoints.gait IS '1=walking, 2=run, 3=climb, 4=descent';

CREATE INDEX idx_waypoints_mission ON waypoints(mission_id, sequence_order);

CREATE TABLE event_logs (
    id              BIGSERIAL PRIMARY KEY,
    timestamp       TIMESTAMPTZ NOT NULL DEFAULT now(),
    mission_id      UUID REFERENCES missions(id),
    source          VARCHAR(64) NOT NULL,
    event_type      VARCHAR(64) NOT NULL,
    node_name       VARCHAR(128),
    status          VARCHAR(32),
    payload         JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON COLUMN event_logs.source IS 'bt_node | mqtt_cmd | ros2_service | system';
COMMENT ON COLUMN event_logs.status IS 'success | failure | running | error';

CREATE INDEX idx_event_logs_mission ON event_logs(mission_id, timestamp);
CREATE INDEX idx_event_logs_time ON event_logs(timestamp);

CREATE TABLE mapping_sessions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rosbag_path     TEXT,
    map_path        TEXT,
    status          VARCHAR(32) NOT NULL DEFAULT 'idle',
    started_at      TIMESTAMPTZ,
    ended_at        TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON COLUMN mapping_sessions.status IS 'idle | recording | recorded | generating | completed | failed';
