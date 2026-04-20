# Robot BT — ROS2 Humble container
# Runs robot-bt Python app + zenoh-bridge-ros2dds in one container.
FROM ros:humble-ros-base-jammy

ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-humble-rclpy \
      ros-humble-geometry-msgs \
      ros-humble-std-srvs \
      ros-humble-example-interfaces \
      ros-humble-rmw-cyclonedds-cpp \
      python3-colcon-common-extensions \
      python3-pip \
      git \
      curl \
      gnupg \
      ca-certificates \
      postgresql-client \
      netcat-openbsd \
   && rm -rf /var/lib/apt/lists/*

# Add Eclipse Zenoh debian repo and install zenoh-bridge-ros2dds.
RUN mkdir -p /etc/apt/keyrings \
 && curl -L https://download.eclipse.org/zenoh/debian-repo/zenoh-public-key \
    | gpg --dearmor --yes --output /etc/apt/keyrings/zenoh-public-key.gpg \
 && echo "deb [signed-by=/etc/apt/keyrings/zenoh-public-key.gpg] https://download.eclipse.org/zenoh/debian-repo/ /" \
    | tee /etc/apt/sources.list.d/zenoh.list > /dev/null \
 && apt-get update \
 && apt-get install -y --no-install-recommends zenoh-bridge-ros2dds \
 && rm -rf /var/lib/apt/lists/*

# Build mola_msgs from source (MOLAorg/mola_msgs) to guarantee message
# definitions match the backend's build exactly.
RUN . /opt/ros/humble/setup.sh \
 && mkdir -p /opt/ros2_ws/src \
 && git clone --depth 1 https://github.com/MOLAorg/mola_msgs.git \
                        /opt/ros2_ws/src/mola_msgs \
 && cd /opt/ros2_ws \
 && colcon build --packages-select mola_msgs \
                 --cmake-args -DCMAKE_BUILD_TYPE=Release \
 && rm -rf build log src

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
