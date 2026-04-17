"""CDR serialization for custom/project-specific ROS2 message types.

Covers:
- AddTwoInts service (used for /set_gait: a=gait_id, b=0)
- Rosbag recording action goal
- Map generation action goal
"""

from __future__ import annotations

import struct

CDR_HEADER = b"\x00\x01\x00\x00"


# ── SetGait via AddTwoInts ──────────────────────────────────────────────────

def serialize_add_two_ints_request(a: int, b: int = 0) -> bytes:
    """Serialize example_interfaces/srv/AddTwoInts_Request.

    Layout: int64 a + int64 b
    """
    return CDR_HEADER + struct.pack("<qq", a, b)


def deserialize_add_two_ints_response(data: bytes) -> dict:
    """Deserialize example_interfaces/srv/AddTwoInts_Response.

    Layout: int64 sum
    """
    offset = 4  # skip CDR header
    total = struct.unpack_from("<q", data, offset)[0]
    return {"sum": total}


# ── Rosbag Recording Action Goal ────────────────────────────────────────────

def serialize_rosbag_record_goal(topics: list[str]) -> bytes:
    """Serialize a rosbag recording action goal.

    Assumed layout: string[] topics
    Wire format: uint32 array_length + (string length + data) per element
    """
    buf = bytearray(CDR_HEADER)

    # Array length
    buf += struct.pack("<I", len(topics))

    for topic in topics:
        encoded = topic.encode("utf-8") + b"\x00"
        buf += struct.pack("<I", len(encoded))
        buf += encoded

    return bytes(buf)


def serialize_rosbag_stop_goal() -> bytes:
    """Serialize a rosbag stop/cancel action goal (empty)."""
    return CDR_HEADER


# ── Map Generation Action Goal ──────────────────────────────────────────────

def serialize_map_generation_goal(bag_path: str) -> bytes:
    """Serialize a map generation action goal.

    Assumed layout: string bag_path
    """
    buf = bytearray(CDR_HEADER)
    encoded = bag_path.encode("utf-8") + b"\x00"
    buf += struct.pack("<I", len(encoded))
    buf += encoded
    return bytes(buf)


def deserialize_map_generation_result(data: bytes) -> dict:
    """Deserialize a map generation action result.

    Assumed layout: bool success + string map_path
    """
    offset = 4  # skip CDR header
    success = struct.unpack_from("<B", data, offset)[0]
    offset += 1

    # Align to 4
    offset += (4 - offset % 4) % 4
    path_len = struct.unpack_from("<I", data, offset)[0]
    offset += 4
    map_path = data[offset : offset + path_len - 1].decode("utf-8")

    return {"success": bool(success), "map_path": map_path}
