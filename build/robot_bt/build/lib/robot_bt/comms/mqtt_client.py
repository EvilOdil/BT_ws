"""MQTT client for receiving commands and publishing status.

Commands arrive on robot/{id}/cmd/... topics and are queued for the main
thread to drain into the py_trees blackboard before each tick.

Status is published to robot/{id}/status/... topics after being logged to
the database.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
from datetime import datetime, timezone
from typing import Any

import paho.mqtt.client as mqtt
from pydantic import BaseModel

from robot_bt.db.queries import log_event
from robot_bt.schemas.mqtt_messages import (
    EStopCmd,
    MappingAbortCmd,
    MappingEndCmd,
    MappingGenerateCmd,
    MappingStartCmd,
    MissionAbortCmd,
    MissionLaunchCmd,
)

logger = logging.getLogger(__name__)

# Map command topic suffixes to (pydantic model, blackboard updates)
COMMAND_HANDLERS: dict[str, tuple[type[BaseModel], dict[str, Any]]] = {
    "mapping/start": (
        MappingStartCmd,
        {"mapping/requested": True},
    ),
    "mapping/end": (
        MappingEndCmd,
        {"mapping/end_requested": True},
    ),
    "mapping/abort": (
        MappingAbortCmd,
        {"mapping/abort_requested": True},
    ),
    "mapping/generate": (
        MappingGenerateCmd,
        {"mapping/generate_requested": True},
    ),
    "mission/abort": (
        MissionAbortCmd,
        {"mission/abort_requested": True},
    ),
    "system/estop": (
        EStopCmd,
        {"system/estop": True},
    ),
}


class MQTTClient:
    """MQTT command listener and status publisher.

    Runs paho-mqtt in a background thread. Commands are queued and drained
    into the blackboard on the main thread before each tree tick.
    """

    def __init__(self, config: dict, robot_id: str, db_session_factory: Any) -> None:
        self._robot_id = robot_id
        self._db_session_factory = db_session_factory
        self._cmd_queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self._lock = threading.Lock()

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"robot_bt_{robot_id}",
        )
        if config.get("username"):
            self._client.username_pw_set(config["username"], config.get("password", ""))

        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message

        self._host = config["host"]
        self._port = config["port"]
        self._keepalive = config.get("keepalive", 60)

    @property
    def _cmd_prefix(self) -> str:
        return f"robot/{self._robot_id}/cmd/"

    @property
    def _status_prefix(self) -> str:
        return f"robot/{self._robot_id}/status/"

    def start(self) -> None:
        """Connect to broker and start background loop."""
        self._client.connect(self._host, self._port, self._keepalive)
        self._client.loop_start()
        logger.info("MQTT client started, connecting to %s:%d", self._host, self._port)

    def stop(self) -> None:
        """Disconnect and stop background loop."""
        self._client.loop_stop()
        self._client.disconnect()
        logger.info("MQTT client stopped")

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        rc: int,
        properties: Any = None,
    ) -> None:
        """Subscribe to all command topics on connect/reconnect."""
        cmd_topic = f"robot/{self._robot_id}/cmd/#"
        client.subscribe(cmd_topic)
        logger.info("Subscribed to %s", cmd_topic)

    def _on_message(
        self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage
    ) -> None:
        """Parse incoming command and queue blackboard updates."""
        topic = msg.topic
        suffix = topic.removeprefix(self._cmd_prefix)

        try:
            payload_str = msg.payload.decode("utf-8")
            payload_data = json.loads(payload_str) if payload_str.strip() else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            logger.warning("Invalid payload on %s: %s", topic, msg.payload)
            return

        # Special handling for mission/launch (has dynamic payload)
        if suffix == "mission/launch":
            try:
                cmd = MissionLaunchCmd(**payload_data)
            except Exception as e:
                logger.error("Invalid mission/launch payload: %s", e)
                return
            self._cmd_queue.put(
                {
                    "mission/requested": True,
                    "mission/id": cmd.mission_id,
                }
            )
            logger.info("Queued mission launch: %s", cmd.mission_id)
            return

        # Handle mapping/generate (has optional session_id)
        if suffix == "mapping/generate":
            try:
                cmd = MappingGenerateCmd(**payload_data)
            except Exception as e:
                logger.error("Invalid mapping/generate payload: %s", e)
                return
            updates: dict[str, Any] = {"mapping/generate_requested": True}
            if cmd.session_id:
                updates["mapping/session_id"] = cmd.session_id
            self._cmd_queue.put(updates)
            logger.info("Queued mapping generate")
            return

        # Standard handlers
        if suffix in COMMAND_HANDLERS:
            model_cls, bb_updates = COMMAND_HANDLERS[suffix]
            try:
                model_cls(**payload_data)
            except Exception as e:
                logger.error("Invalid payload for %s: %s", suffix, e)
                return
            self._cmd_queue.put(dict(bb_updates))
            logger.info("Queued command: %s", suffix)
        else:
            logger.warning("Unknown command topic: %s", topic)

    def drain_to_blackboard(self, blackboard: Any) -> None:
        """Drain queued commands into the blackboard. Call from main thread.

        Also resets abort flags when starting new mapping/mission to allow
        restart after an abort.
        """
        while True:
            try:
                updates = self._cmd_queue.get_nowait()
            except queue.Empty:
                break
            for key, value in updates.items():
                try:
                    blackboard.set(key, value)
                except KeyError:
                    blackboard.register_key(
                        key=key,
                        access=2,  # py_trees.common.Access.WRITE
                    )
                    blackboard.set(key, value)

            # Reset abort flags when starting new operations
            if updates.get("mapping/requested") is True:
                try:
                    blackboard.set("mapping/abort_requested", False)
                except KeyError:
                    pass
            if updates.get("mission/requested") is True:
                try:
                    blackboard.set("mission/abort_requested", False)
                except KeyError:
                    pass

            logger.debug("Drained to blackboard: %s", list(updates.keys()))

    def publish_status(self, topic_suffix: str, payload: BaseModel | dict) -> None:
        """Publish a status message after logging to the database.

        Args:
            topic_suffix: e.g. "mapping", "mission", "waypoint", "error"
            payload: Pydantic model or dict to serialize as JSON
        """
        if isinstance(payload, BaseModel):
            payload_dict = payload.model_dump(mode="json")
        else:
            payload_dict = payload

        # Ensure timestamp
        if "timestamp" not in payload_dict:
            payload_dict["timestamp"] = datetime.now(timezone.utc).isoformat()

        # Log to database first
        try:
            session = self._db_session_factory()
            log_event(
                session,
                source="mqtt_status",
                event_type=f"status/{topic_suffix}",
                status=payload_dict.get("status"),
                payload=payload_dict,
                mission_id=payload_dict.get("mission_id"),
            )
            session.close()
        except Exception:
            logger.exception("Failed to log status to DB before MQTT publish")

        # Publish to MQTT
        topic = f"{self._status_prefix}{topic_suffix}"
        message = json.dumps(payload_dict)
        self._client.publish(topic, message, qos=1)
        logger.debug("Published status to %s", topic)
