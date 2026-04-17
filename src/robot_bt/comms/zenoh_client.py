"""Thin wrapper around a Zenoh session for ROS2 bridge communication."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import zenoh

logger = logging.getLogger(__name__)


class ZenohClient:
    """Manages a Zenoh session and provides pub/sub/query helpers."""

    def __init__(self, config: dict) -> None:
        zenoh_cfg = zenoh.Config()

        # The BT computer listens — the ROS2 bridge on the backend connects to us.
        # Backend alias: zenoh-bridge-ros2dds -e tcp/<BT_IP>:7447
        listen_endpoint = config.get("listen", "tcp/0.0.0.0:7447")
        zenoh_cfg.insert_json5("listen/endpoints", f'["{listen_endpoint}"]')

        self._session = zenoh.open(zenoh_cfg)
        logger.info("Zenoh session listening on %s", listen_endpoint)

    def publish(self, key_expr: str, payload: bytes) -> None:
        """Publish to a Zenoh key-expression (maps to a ROS2 topic)."""
        self._session.put(key_expr, payload)
        logger.debug("Published to %s (%d bytes)", key_expr, len(payload))

    def call_service(
        self, service_name: str, request_payload: bytes, timeout_s: float = 5.0
    ) -> bytes | None:
        """Call a ROS2 service through the Zenoh bridge.

        The zenoh-plugin-ros2dds maps services as:
          Request:  rq/<service_name>Request
          Reply:    rr/<service_name>Reply

        We use Zenoh get() (query) to send the request and receive the reply.
        """
        request_key = f"rq{service_name}Request"
        reply_key = f"rr{service_name}Reply"
        logger.debug("Service call: %s", request_key)

        replies = self._session.get(
            request_key,
            payload=request_payload,
            timeout=timeout_s,
        )

        for reply in replies:
            if reply.ok is not None:
                logger.debug("Service reply from %s", reply_key)
                return bytes(reply.ok.payload)
            else:
                logger.warning("Service error reply: %s", reply.err)

        logger.error("Service call %s timed out after %.1fs", service_name, timeout_s)
        return None

    def subscribe(self, key_expr: str, callback: Any) -> zenoh.Subscriber:
        """Subscribe to a Zenoh key-expression."""
        return self._session.declare_subscriber(key_expr, callback)

    def close(self) -> None:
        """Close the Zenoh session."""
        self._session.close()
        logger.info("Zenoh session closed")
