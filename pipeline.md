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
        Main[Main tick loop<br/>tick_rate_s = 0.1]
        BB[(py_trees Blackboard)]
        Tree[Behavior Tree]
        Bridge[ROS2Bridge<br/>rclpy Node]
        Exec[MultiThreadedExecutor<br/>spin thread]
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

    Operator -- cmd/# JSON --> Broker
    Broker -- subscribe robot/ID/cmd/# --> MQTTC
    MQTTC -- validate + enqueue --> Queue
    Queue -- drain_to_blackboard --> BB
    Main -- reads --> BB
    Main -- tick --> Tree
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
    Tree -- publish_status --> MQTTC
    Tree -- log_event / update --> DB
    MQTTC -- status/# JSON --> Broker
    Broker -- status --> Operator
```

---

## 2. Process model

`main.py` wires three concurrent execution contexts, all sharing the
blackboard and database session factory.

```mermaid
flowchart TB
    subgraph P[robot-bt process]
        direction LR
        T1[Main thread<br/>tick loop]
        T2[rclpy spin thread<br/>MultiThreadedExecutor]
        T3[paho-mqtt loop thread]
    end

    T3 -- queue.put --> T1
    T1 -- drain --> BB[(Blackboard)]
    T1 -- tick --> BT[Behavior Tree]
    BT -- call_async / publish --> T2
    T2 -- future.done<br/>pose callback --> BT
    BT -- publish_status --> T3
    BT -- SQLAlchemy session --> DB[(PostgreSQL)]
```

Key invariant: **all blackboard writes from MQTT happen on the main thread**
via `drain_to_blackboard` just before `tree.tick()` — the paho callback only
enqueues dicts, never touches py_trees directly.

---

## 3. Behavior tree structure

```mermaid
flowchart TB
    Root{{"Root<br/>Selector (memory=False)"}}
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

Selector `memory=False` → each tick re-evaluates from the left, so
mapping wins over navigation when both flags are set and the idle node
keeps the tree RUNNING whenever neither subtree is active.

---

## 4. Mission lifecycle (sequence)

```mermaid
sequenceDiagram
    autonumber
    participant Op as Operator
    participant B as MQTT Broker
    participant M as MQTTClient
    participant Q as cmd_queue
    participant T as Tick loop
    participant R as ROS2Bridge
    participant BE as Backend (via Zenoh)
    participant DB as PostgreSQL

    Op->>B: pub robot/01/cmd/mission/launch {mission_id}
    B->>M: on_message
    M->>Q: put {mission/requested, mission/id}
    T->>Q: drain_to_blackboard
    T->>T: tree.tick()
    T->>DB: SELECT waypoints WHERE mission_id=...
    DB-->>T: [wp1, wp2, wp3]
    T->>R: start_mola_slam() → call_async
    R->>BE: /mola_runtime_param_set (active:true)
    BE-->>R: success
    T->>R: publish_initial_pose()
    R->>BE: /initialpose (PoseWithCovarianceStamped)
    T->>DB: log_event mola_started
    T->>M: publish_status mission=active
    M->>B: robot/01/status/mission

    loop each waypoint
        T->>R: set_gait(gait) → call_async
        R->>BE: /set_gait AddTwoInts{a=gait,b=0}
        T->>R: publish_goal_pose(x,y,z,...)
        R->>BE: /goal_pose PoseStamped
        BE-->>R: /robot_pose stream
        Note over T,R: tick polls distance_to() until ≤ tolerance_m<br/>or waypoint_timeout_s
        T->>M: publish_status waypoint=reached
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
what keeps the 10 Hz tick loop responsive:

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
pattern but polls `/robot_pose` distance instead of a service future.
