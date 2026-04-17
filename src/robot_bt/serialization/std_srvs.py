"""CDR serialization for std_srvs service request/response types.

Covers SetBool and Trigger services used to start/stop SLAM algorithms.
"""

from __future__ import annotations

import struct

CDR_HEADER = b"\x00\x01\x00\x00"


def serialize_set_bool_request(value: bool) -> bytes:
    """Serialize std_srvs/srv/SetBool_Request.

    Layout: bool data (1 byte)
    """
    return CDR_HEADER + struct.pack("<B", int(value))


def deserialize_set_bool_response(data: bytes) -> dict:
    """Deserialize std_srvs/srv/SetBool_Response.

    Layout: bool success + string message
    """
    # Skip CDR header
    offset = 4
    success = struct.unpack_from("<B", data, offset)[0]
    offset += 1

    # Align to 4 bytes for string length
    offset += (4 - offset % 4) % 4
    msg_len = struct.unpack_from("<I", data, offset)[0]
    offset += 4
    message = data[offset : offset + msg_len - 1].decode("utf-8")  # exclude null

    return {"success": bool(success), "message": message}


def serialize_trigger_request() -> bytes:
    """Serialize std_srvs/srv/Trigger_Request.

    Trigger has an empty request.
    """
    return CDR_HEADER


def deserialize_trigger_response(data: bytes) -> dict:
    """Deserialize std_srvs/srv/Trigger_Response.

    Layout: bool success + string message
    """
    return deserialize_set_bool_response(data)
