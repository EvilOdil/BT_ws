# Robot BT — ROS2 Humble container
# Runs robot-bt Python app + zenoh-bridge-ros2dds in one container.
FROM ros:humble-ros-base-jammy

ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-humble-rclpy \
      ros-humble-geometry-msgs \
      ros-humble-std-srvs \
      ros-humble-example-interfaces \
      ros-humble-zenoh-bridge-ros2dds \
      ros-humble-rmw-cyclonedds-cpp \
      python3-colcon-common-extensions \
      python3-pip \
      git \
      postgresql-client \
      netcat-openbsd \
   && rm -rf /var/lib/apt/lists/*

# Try apt binary for mola_msgs; fall back to source build.
RUN . /opt/ros/humble/setup.sh \
 && apt-get update \
 && (apt-get install -y --no-install-recommends ros-humble-mola-msgs \
       && touch /opt/mola_msgs_from_apt \
     || echo "ros-humble-mola-msgs not in apt; source build will run") \
 ; rm -rf /var/lib/apt/lists/*

RUN if [ ! -f /opt/mola_msgs_from_apt ]; then \
      . /opt/ros/humble/setup.sh \
      && mkdir -p /opt/ros2_ws/src \
      && git clone --depth 1 https://github.com/MOLAorg/mola_msgs.git \
                             /opt/ros2_ws/src/mola_msgs \
      && cd /opt/ros2_ws \
      && colcon build --packages-select mola_msgs \
                      --cmake-args -DCMAKE_BUILD_TYPE=Release \
      && rm -rf build log src ; \
    fi

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --no-cache-dir --no-build-isolation \
      "py-trees>=2.4.0" \
      "paho-mqtt>=2.0" \
      "sqlalchemy>=2.0" \
      "psycopg2-binary>=2.9" \
      "pydantic>=2.0" \
      "pyyaml>=6.0"

COPY src/ ./src/
COPY config/ ./config/
RUN pip install --no-cache-dir --no-build-isolation -e .

COPY config/cyclonedds.xml /etc/cyclonedds.xml
ENV CYCLONEDDS_URI=file:///etc/cyclonedds.xml
ENV RMW_IMPLEMENTATION=rmw_cyclonedds_cpp

COPY scripts/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
CMD ["config/default.yaml"]
