# Robot BT — Pipeline Overview

End-to-end flow of the `robot-bt` application: how an MQTT command lands on
the broker, propagates through the behavior tree, drives ROS2 service calls
and topic publishes to the backend, and returns status back out via MQTT and
PostgreSQL.

---

## 1. System-level pipeline

```mermaid
flowchart LR
    Operator[Operator / UI]
    Broker[(Mosquitto MQTT<br/>localhost:1883)]
    DB[(PostgreSQL<br/>robot_bt)]

    subgraph BT["BT Computer — robot-bt process"]
        direction TB
        MQTTC[MQTTClient<br/>paho bg thread]
        Queue[[cmd_queue]]
        BB[(py_trees Blackboard)]
        Tree[Behavior Tree<br/>py_trees_ros.trees.BehaviourTree]
        Bridge[ROS2Bridge<br/>rclpy Node: robot_bt]
        TreeNode[Tree ROS Node<br/>robot_bt_tree]
        Exec[MultiThreadedExecutor<br/>spins robot_bt + robot_bt_tree]
    end

    ZenohBT[zenoh-bridge-ros2dds<br/>BT side]
    ZenohBE[zenoh-bridge-ros2dds<br/>backend :7447]

    subgraph Backend["Backend Computer 192.168.8.181"]
        MOLA[/mola_runtime_param_set/]
        DLIO[/dlio/start, /dlio/stop/]
        Gait[/set_gait/]
        Goal[/goal_pose, /initialpose/]
        Pose[/robot_pose/]
    end

    Viewer[py_trees_ros_viewer]

    Operator -- cmd/# JSON --> Broker
    Broker -- subscribe robot/ID/cmd/# --> MQTTC
    MQTTC -- validate + enqueue --> Queue
    Queue -- pre_tick_handler drain --> BB
    Exec -- tick_tock timer --> Tree
    Tree -- reads --> BB
    Tree -- calls --> Bridge
    Bridge <-- DDS --> ZenohBT
    ZenohBT <-- TCP 7447 --> ZenohBE
    ZenohBE <-- DDS --> MOLA
    ZenohBE <-- DDS --> DLIO
    ZenohBE <-- DDS --> Gait
    ZenohBE <-- DDS --> Goal
    ZenohBE -- /robot_pose --> ZenohBT
    ZenohBT -- subscription --> Bridge
    Exec -. spins .- Bridge
    Exec -. spins .- TreeNode
    Tree -- snapshot stream --> TreeNode
    TreeNode -- snapshot_streams/open|close --> Viewer
    Tree -- publish_status --> MQTTC
    Tree -- log_event / update --> DB
    MQTTC -- status/# JSON --> Broker
    Broker -- status --> Operator
```

---

## 2. Process model

`main.py` runs a single `MultiThreadedExecutor` that handles all concurrent
activity. The tick fires as a ROS timer callback registered on `tree.node`,
so service response callbacks and tick callbacks share the same thread pool.

```mermaid
flowchart TB
    subgraph P[robot-bt process]
        direction LR
        T1[MultiThreadedExecutor<br/>main thread — executor.spin]
        T2[paho-mqtt loop thread]
    end

    T2 -- queue.put --> Q[[cmd_queue]]
    Q -- pre_tick_handler --> BB[(Blackboard)]
    T1 -- tick_tock timer fires --> BT[Behavior Tree]
    BT -- reads/writes --> BB
    BT -- call_async / publish --> Bridge[ROS2Bridge node]
    Bridge -- future resolved --> BT
    Bridge -- pose callback --> BT
    BT -- publish_status --> T2
    BT -- SQLAlchemy session --> DB[(PostgreSQL)]
    T1 -. spins snapshot services .- TreeNode[robot_bt_tree node]
```

Key invariants:
- **Tick and service callbacks share one executor** — no race between
  `future.done()` polling and future resolution
- **All blackboard writes from MQTT happen via `pre_tick_handler`** — the
  paho callback only enqueues dicts; it never touches py_trees directly
- **`robot_bt_tree` node exposes snapshot stream services** — this is what
  the py_trees_ros_viewer discovers and connects to

---

## 3. Behavior tree structure

```mermaid
flowchart TB
    Root{{"Root<br/>Selector (memory=True)"}}
    Map[Mapping<br/>Sequence]
    Nav[Navigation<br/>Sequence]
    Idle((Idle<br/>RUNNING))

    Root --> Map
    Root --> Nav
    Root --> Idle

    subgraph MapSubtree[Mapping subtree]
        direction TB
        M1[CheckBlackboardFlag<br/>mapping/requested]
        M2[StartDLIO<br/>/dlio/start]
        M3[StartRosbag<br/>DB: create_mapping_session]
        M4[ReportStatus<br/>mapping=recording]
        M5[WaitForBlackboardFlag<br/>mapping/end_requested]
        M6[StopRosbag]
        M7[WaitForBlackboardFlag<br/>mapping/generate_requested]
        M8[GenerateMap]
        M9[StopDLIO<br/>/dlio/stop]
        M10[ReportStatus<br/>mapping=completed]
        M11[ResetBlackboardKeys]
        M1 --> M2 --> M3 --> M4 --> M5 --> M6 --> M7 --> M8 --> M9 --> M10 --> M11
    end

    subgraph NavSubtree[Navigation subtree]
        direction TB
        N1[CheckBlackboardFlag<br/>mission/requested]
        N2[LoadMissionWaypoints<br/>DB read]
        N3[StartMOLA<br/>/mola_runtime_param_set]
        N4[PublishInitialPose<br/>/initialpose]
        N5[ReportStatus<br/>mission=active]
        N6{{"WPLoop (Repeat → FailureIsSuccess)"}}
        NL1[GetNextWaypoint]
        NL2[SetGaitPattern<br/>/set_gait]
        NL3[NavigateToWaypoint<br/>/goal_pose + /robot_pose]
        NL4[ReportWaypointDone<br/>MQTT + DB]
        N7[StopMOLA]
        N8[ReportStatus<br/>mission=completed]
        N9[ResetBlackboardKeys]
        N1 --> N2 --> N3 --> N4 --> N5 --> N6 --> N7 --> N8 --> N9
        N6 --- NL1 --> NL2 --> NL3 --> NL4
    end

    Map -.expands.-> MapSubtree
    Nav -.expands.-> NavSubtree
```

Selector `memory=True` → once a child is RUNNING, the selector "remembers"
and stays on that child until it completes (SUCCESS or FAILURE). This prevents
mapping from interrupting an active navigation (or vice versa). New commands
are queued and start only when the current operation finishes. The idle node
keeps the tree RUNNING whenever neither mapping nor navigation is active.

---

## 4. Mission lifecycle (sequence)

```mermaid
sequenceDiagram
    autonumber
    participant Op as Operator
    participant B as MQTT Broker
    participant M as MQTTClient
    participant Q as cmd_queue
    participant T as Tick (timer cb)
    participant R as ROS2Bridge
    participant BE as Backend (via Zenoh)
    participant DB as PostgreSQL

    Op->>B: pub robot/01/cmd/mission/launch {mission_id: "MisENTC0001"}
    B->>M: on_message
    M->>Q: put {mission/requested, mission/id}
    T->>Q: pre_tick_handler drain_to_blackboard
    T->>T: tree.tick()
    T->>DB: SELECT waypoints WHERE mission_id=...
    DB-->>T: [wp1(Way01001), wp2(Way01002), wp3(Way01003)]
    T->>R: start_mola_slam() → call_async
    R->>BE: /mola_runtime_param_set (active:true)
    BE-->>R: success (future resolved in same executor)
    T->>R: publish_initial_pose()
    R->>BE: /initialpose (PoseWithCovarianceStamped)
    T->>DB: log_event mola_started
    T->>M: publish_status mission=active
    M->>B: robot/01/status/mission

    loop each waypoint (x, y, z positions only)
        T->>R: set_gait(gait) → call_async
        R->>BE: /set_gait AddTwoInts{a=gait,b=0}
        T->>R: publish_goal_point(x,y,z)
        R->>BE: /goal_point PointStamped
        BE-->>R: /robot_pose stream
        Note over T,R: tick polls distance_to() until ≤ tolerance_m<br/>or waypoint_timeout_s
        T->>M: publish_status waypoint=reached (with waypoint_id)
        T->>DB: log_event waypoint_reached
    end

    T->>R: stop_mola_slam()
    R->>BE: /mola_runtime_param_set (active:false)
    T->>M: publish_status mission=completed
    T->>DB: update_mission_status completed
    M->>B: robot/01/status/mission
    B->>Op: status stream
```

---

## 5. Command & status surfaces

| Direction | MQTT topic (robot_id=`robot_01`) | Blackboard / DB effect |
|---|---|---|
| cmd in  | `robot/robot_01/cmd/mission/launch`      | `mission/requested=True`, `mission/id=<uuid>` |
| cmd in  | `robot/robot_01/cmd/mission/abort`       | `mission/abort_requested=True` |
| cmd in  | `robot/robot_01/cmd/mapping/start`       | `mapping/requested=True` |
| cmd in  | `robot/robot_01/cmd/mapping/end`         | `mapping/end_requested=True` |
| cmd in  | `robot/robot_01/cmd/mapping/generate`    | `mapping/generate_requested=True` |
| cmd in  | `robot/robot_01/cmd/system/estop`        | `system/estop=True` |
| status out | `robot/robot_01/status/mission`        | logged as `status/mission` in `event_logs` |
| status out | `robot/robot_01/status/waypoint`       | logged as `status/waypoint` in `event_logs` |
| status out | `robot/robot_01/status/mapping`        | logged as `status/mapping` in `event_logs` |

Every status publish in `MQTTClient.publish_status` writes to
`event_logs` **before** broadcasting, so the DB is the authoritative
history even if a subscriber misses a message.

---

## 6. Non-blocking service-call pattern

Every leaf that calls a ROS2 service follows the same shape, which is
what keeps the tick loop responsive. Because ticks are timer callbacks
in the same executor that processes service responses, a future dispatched
in `initialise()` will be resolved before or during the next `update()` call.

```mermaid
flowchart LR
    A[initialise<br/>future = call_async] --> B{update}
    B -- "not done" --> R((RUNNING))
    B -- "done + success" --> S((SUCCESS))
    B -- "done + failure" --> F((FAILURE))
    R --> B
```

Applies to `StartDlioSlam`, `StopDlioSlam`, `StartMolaSlam`,
`StopMolaSlam`, and `SetGaitPattern`. `NavigateToWaypoint` uses the same
RUNNING/SUCCESS/FAILURE shape but polls `/robot_pose` distance instead of
a service future.
