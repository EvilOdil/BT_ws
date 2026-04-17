Step 1 — On the ROS2 Backend Computer: Start the Zenoh Bridge                                                                                                                         
                                                                                                                                                                                        
  Install the Zenoh ROS2 DDS bridge if not already installed:                                                                                                                           
  # On the ROS2 backend machine                                                                                                                                                         
  sudo apt install ros-<distro>-zenoh-bridge-ros2dds
  # OR via cargo:                                                                                                                                                                       
  cargo install zenoh-bridge-ros2dds
                                                                                                                                                                                        
  Launch it, binding to the backend machine's IP so the BT computer can connect:
  ros2 run zenoh_bridge_ros2dds zenoh_bridge_ros2dds \                                                                                                                                  
    --config '{"listen": {"endpoints": ["tcp/0.0.0.0:7447"]}}'
                                                                                                                                                                                        
  Verify it's listening:                                                                                                                                                                
  ss -tlnp | grep 7447                                                                                                                                                                  
  # Should show: LISTEN 0.0.0.0:7447                                                                                                                                                    
                                                                                                                                                                                        
  ---                                      
  Step 2 — Set the Backend IP in the BT Workspace
                                                                                                                                                                                        
  On the BT computer, copy the env file and set the backend IP:
  cd /home/odilj/Documents/BT_ws                                                                                                                                                        
  cp .env.example .env                     
  nano .env                                                                                                                                                                             
                                           
  Change this line to match the actual backend machine IP:                                                                                                                              
  ZENOH_CONNECT=tcp/192.168.X.X:7447                                                                                                                                                    
                                                                                                                                                                                        
  Or edit config/default.yaml directly:                                                                                                                                                 
  zenoh:                                                                                                                                                                                
    connect: "tcp/192.168.X.X:7447"      
                                                                                                                                                                                        
  Test connectivity from the BT machine:   
  nc -zv 192.168.X.X 7447                                                                                                                                                               
  # Expected: Connection succeeded
                                                                                                                                                                                        
  ---                                      
  Step 3 — Start PostgreSQL              
                                                                                                                                                                                        
  # Start the DB (if not already running)
  sudo systemctl start postgresql                                                                                                                                                       
                                                                                                                                                                                        
  # Create the database and user (first time only)
  sudo -u postgres psql <<EOF                                                                                                                                                           
  CREATE USER robot WITH PASSWORD 'changeme';
  CREATE DATABASE robot_bt OWNER robot;                                                                                                                                                 
  EOF
                                                                                                                                                                                        
  # Apply the schema (first time only)     
  psql -U robot -d robot_bt -f /home/odilj/Documents/BT_ws/sql/schema.sql
                                                                                                                                                                                        
  ---
  Step 4 — Start the MQTT Broker                                                                                                                                                        
                                           
  # Install if needed                    
  sudo apt install mosquitto mosquitto-clients                                                                                                                                          
   
  # Start                                                                                                                                                                               
  sudo systemctl start mosquitto           
                                         
  # Verify
  mosquitto_sub -t "robot/#" -v &   # monitor all robot topics
                                                                                                                                                                                        
  ---                                                                                                                                                                                   
  Step 5 — Install the Python Package                                                                                                                                                   
                                                                                                                                                                                        
  cd /home/odilj/Documents/BT_ws           
  pip install -e .                       

  ---
  Step 6 — Insert a Test Mission into the Database
                                                                                                                                                                                        
  Before launching a mission, the mission and its waypoints must exist in the DB:
                                                                                                                                                                                        
  -- Connect: psql -U robot -d robot_bt    
                                                                                                                                                                                        
  INSERT INTO missions (id, name, status) VALUES
    ('a1b2c3d4-0000-0000-0000-000000000001', 'test_mission_01', 'created');                                                                                                             
                                                                                                                                                                                        
  INSERT INTO waypoints                  
    (mission_id, sequence_order, label, pos_x, pos_y, pos_z, ori_z, ori_w, gait)                                                                                                        
  VALUES                                                                                                                                                                                
    ('a1b2c3d4-0000-0000-0000-000000000001', 0, 'wp_1', 2.0,  1.5,  0.0, 0.0, 1.0, 1),
    ('a1b2c3d4-0000-0000-0000-000000000001', 1, 'wp_2', 5.0,  3.0,  0.0, 0.0, 1.0, 2),                                                                                                  
    ('a1b2c3d4-0000-0000-0000-000000000001', 2, 'wp_3', 8.0, -1.0,  0.0, 0.0, 1.0, 3);                                                                                                  
                                                                                                                                                                                        
  ---                                                                                                                                                                                   
  Step 7 — Launch the Behavior Tree                                                                                                                                                     
                                           
  cd /home/odilj/Documents/BT_ws         

  # With .env loaded:                                                                                                                                                                   
  export $(cat .env | xargs)
  robot-bt config/default.yaml                                                                                                                                                          
                                                                                                                                                                                        
  # OR override directly:                
  ZENOH_CONNECT=tcp/192.168.X.X:7447 robot-bt config/default.yaml                                                                                                                       
                                                                                                                                                                                        
  Expected startup output:               
  [INFO] Zenoh session opened, connecting to tcp/192.168.X.X:7447                                                                                                                       
  [INFO] Subscribed to robot pose at rt/robot_pose               
  [INFO] MQTT client started, connecting to localhost:1883                                                                                                                              
  [INFO] Behavior tree ready                                                                                                                                                            
  [INFO] Starting tick loop (rate=0.10s)                                                                                                                                                
                                                                                                                                                                                        
  ---                                      
  Step 8 — Trigger Mission Launch via MQTT                                                                                                                                              
                                           
  This is the single message that starts everything — MOLA SLAM activation, initial pose, and waypoint loop:
                                                                                                                                                                                        
  Topic:
  robot/robot_01/cmd/mission/launch                                                                                                                                                     
                                           
  Payload:                                                                                                                                                                              
  {"mission_id": "a1b2c3d4-0000-0000-0000-000000000001"}
                                                                                                                                                                                        
  Send it:                                                                                                                                                                              
  mosquitto_pub -t "robot/robot_01/cmd/mission/launch" \
    -m '{"mission_id": "a1b2c3d4-0000-0000-0000-000000000001"}'                                                                                                                         
                                           
  ---                                                                                                                                                                                   
  What Happens Next (in order)
                                                                                                                                                                                        
  1. BT receives msg → sets bb['mission/requested'] = True
  2. CheckMissionRequested  → SUCCESS                                                                                                                                                   
  3. LoadMissionWaypoints   → reads 3 waypoints from DB into blackboard                                                                                                                 
  4. StartMolaSlam          → calls /mola_runtime_param_set via Zenoh bridge                                                                                                            
                               (active: true) → MOLA LidarOdometry activates                                                                                                            
  5. PublishInitialPose     → publishes to /initialpose via Zenoh                                                                                                                       
  6. ReportMissionStart     → MQTT: robot/robot_01/status/mission                                                                                                                       
                               {"mission_id": "...", "status": "active", ...}                                                                                                           
  7. [Waypoint 1]                                                                                                                                                                       
     SetGaitPattern         → /set_gait service (a=1, b=0)  ← walking                                                                                                                   
     NavigateToWaypoint     → publishes to /goal_pose (x=2.0, y=1.5, z=0.0)                                                                                                             
     WaitForProximity       → polls /robot_pose until within 0.5m                                                                                                                       
     ReportWaypointDone     → MQTT: robot/robot_01/status/waypoint                                                                                                                      
  8. [Waypoint 2]  gait=2 (run), goal=(5.0, 3.0, 0.0)                                                                                                                                   
  9. [Waypoint 3]  gait=3 (climb), goal=(8.0, -1.0, 0.0)                                                                                                                                
  10. StopMolaSlam          → /mola_runtime_param_set (active: false)                                                                                                                   
  11. ReportMissionComplete → MQTT: robot/robot_01/status/mission                                                                                                                       
                               {"status": "completed", ...}
                                                                                                                                                                                        
  ---                                      
  Monitor Status in Real Time            
                                                                                                                                                                                        
  # Watch all status topics
  mosquitto_sub -t "robot/robot_01/status/#" -v                                                                                                                                         
                                                                                                                                                                                        
  # Watch mission progress only          
  mosquitto_sub -t "robot/robot_01/status/mission" -v                                                                                                                                   
                                           
  # Abort the mission mid-flight                                                                                                                                                        
  mosquitto_pub -t "robot/robot_01/cmd/mission/abort" -m '{}'