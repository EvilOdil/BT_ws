"""CDR serialization for geometry_msgs types used via Zenoh-ROS2 bridge.

The Zenoh ROS2 DDS bridge expects raw CDR-encoded payloads.
CDR (Common Data Representation) uses little-endian encoding with
4-byte alignment for the encapsulation header.

Wire format: 4-byte CDR header (0x00, 0x01, 0x00, 0x00) + serialized fields.
"""

from __future__ import annotations

import struct
import time

# CDR little-endian encapsulation header
CDR_HEADER = b"\x00\x01\x00\x00"


def _serialize_string(s: str) -> bytes:
    """Serialize a CDR string: 4-byte length (including null) + data + null byte."""
    encoded = s.encode("utf-8") + b"\x00"
    return struct.pack("<I", len(encoded)) + encoded


def _pad_to(data: bytes, alignment: int) -> bytes:
    """Pad data to the given alignment boundary."""
    remainder = len(data) % alignment
    if remainder:
        data += b"\x00" * (alignment - remainder)
    return data


def _make_header_stamp() -> bytes:
    """Serialize std_msgs/Header with current timestamp and empty frame_id."""
    now = time.time()
    sec = int(now)
    nanosec = int((now - sec) * 1e9)
    # stamp: sec (int32) + nanosec (uint32)
    return struct.pack("<iI", sec, nanosec)


def serialize_pose_with_covariance_stamped(
    *,
    frame_id: str,
    pos_x: float,
    pos_y: float,
    pos_z: float,
    ori_x: float = 0.0,
    ori_y: float = 0.0,
    ori_z: float = 0.0,
    ori_w: float = 1.0,
    covariance: list[float] | None = None,
) -> bytes:
    """Serialize geometry_msgs/msg/PoseWithCovarianceStamped to CDR bytes.

    Message layout:
      Header header
        builtin_interfaces/Time stamp
          int32 sec
          uint32 nanosec
        string frame_id
      PoseWithCovariance pose
        Pose pose
          Point position (float64 x, y, z)
          Quaternion orientation (float64 x, y, z, w)
        float64[36] covariance
    """
    if covariance is None:
        covariance = [0.0] * 36

    buf = bytearray(CDR_HEADER)

    # Header.stamp
    buf += _make_header_stamp()

    # Header.frame_id (string)
    buf += _serialize_string(frame_id)

    # Align to 8-byte boundary before doubles
    buf = bytearray(_pad_to(bytes(buf), 8))

    # Pose.position (3 x float64)
    buf += struct.pack("<ddd", pos_x, pos_y, pos_z)

    # Pose.orientation (4 x float64)
    buf += struct.pack("<dddd", ori_x, ori_y, ori_z, ori_w)

    # Covariance (36 x float64)
    buf += struct.pack("<" + "d" * 36, *covariance)

    return bytes(buf)


def serialize_pose_stamped(
    *,
    frame_id: str,
    pos_x: float,
    pos_y: float,
    pos_z: float,
    ori_x: float = 0.0,
    ori_y: float = 0.0,
    ori_z: float = 0.0,
    ori_w: float = 1.0,
    stamp_sec: int = 0,
    stamp_nanosec: int = 0,
) -> bytes:
    """Serialize geometry_msgs/msg/PoseStamped to CDR bytes.

    Equivalent to:
      ros2 topic pub /goal_pose geometry_msgs/msg/PoseStamped "{
        header: {stamp: {sec: 0, nanosec: 0}, frame_id: 'map'},
        pose: {position: {x: ..., y: ..., z: ...},
               orientation: {x: ..., y: ..., z: ..., w: ...}}
      }" -1

    Message layout:
      Header header
        builtin_interfaces/Time stamp (int32 sec, uint32 nanosec)
        string frame_id
      Pose pose
        Point position (float64 x, y, z)
        Quaternion orientation (float64 x, y, z, w)
    """
    buf = bytearray(CDR_HEADER)

    # Header.stamp -- default to zero to match user's example `{sec: 0, nanosec: 0}`
    buf += struct.pack("<iI", stamp_sec, stamp_nanosec)

    # Header.frame_id
    buf += _serialize_string(frame_id)

    # Align to 8 bytes for doubles
    buf = bytearray(_pad_to(bytes(buf), 8))

    # Pose.position
    buf += struct.pack("<ddd", pos_x, pos_y, pos_z)

    # Pose.orientation
    buf += struct.pack("<dddd", ori_x, ori_y, ori_z, ori_w)

    return bytes(buf)


def deserialize_pose_stamped(data: bytes) -> dict:
    """Deserialize geometry_msgs/msg/PoseStamped from CDR bytes.

    Used by the robot pose subscription to detect waypoint reach.
    """
    offset = 4  # skip CDR header

    # Header.stamp
    sec, nanosec = struct.unpack_from("<iI", data, offset)
    offset += 8

    # Header.frame_id (string)
    frame_len = struct.unpack_from("<I", data, offset)[0]
    offset += 4
    frame_id = data[offset : offset + frame_len - 1].decode("utf-8")
    offset += frame_len

    # Align to 8 bytes for doubles
    align = (8 - offset % 8) % 8
    offset += align

    # Pose.position
    pos_x, pos_y, pos_z = struct.unpack_from("<ddd", data, offset)
    offset += 24

    # Pose.orientation
    ori_x, ori_y, ori_z, ori_w = struct.unpack_from("<dddd", data, offset)

    return {
        "stamp": {"sec": sec, "nanosec": nanosec},
        "frame_id": frame_id,
        "position": {"x": pos_x, "y": pos_y, "z": pos_z},
        "orientation": {"x": ori_x, "y": ori_y, "z": ori_z, "w": ori_w},
    }
