"""Common/shared behaviour nodes used across subtrees."""

from __future__ import annotations

import logging
from typing import Any

import py_trees

from robot_bt.comms.mqtt_client import MQTTClient
from robot_bt.db.queries import log_event

logger = logging.getLogger(__name__)


class ReportStatus(py_trees.behaviour.Behaviour):
    """Publish a status message via MQTT and log to DB. Always returns SUCCESS."""

    def __init__(
        self,
        name: str,
        mqtt_client: MQTTClient,
        topic_suffix: str,
        payload: dict[str, Any],
        db_session_factory: Any = None,
    ) -> None:
        super().__init__(name)
        self._mqtt = mqtt_client
        self._topic_suffix = topic_suffix
        self._payload = payload
        self._db_session_factory = db_session_factory

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        # Read mission_id if available
        self.bb.register_key(key="mission/id", access=py_trees.common.Access.READ)
        self.bb.register_key(
            key="mapping/session_id", access=py_trees.common.Access.READ
        )

    def update(self) -> py_trees.common.Status:
        payload = dict(self._payload)

        # Inject context from blackboard
        try:
            mission_id = self.bb.get("mission/id")
            if mission_id:
                payload.setdefault("mission_id", mission_id)
        except KeyError:
            pass

        try:
            session_id = self.bb.get("mapping/session_id")
            if session_id:
                payload.setdefault("session_id", session_id)
        except KeyError:
            pass

        self._mqtt.publish_status(self._topic_suffix, payload)
        logger.info("Reported status: %s / %s", self._topic_suffix, payload)
        return py_trees.common.Status.SUCCESS


class LogEvent(py_trees.behaviour.Behaviour):
    """Log an event to the database. Always returns SUCCESS."""

    def __init__(
        self,
        name: str,
        db_session_factory: Any,
        source: str,
        event_type: str,
        status: str = "success",
    ) -> None:
        super().__init__(name)
        self._db_session_factory = db_session_factory
        self._source = source
        self._event_type = event_type
        self._status = status

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key="mission/id", access=py_trees.common.Access.READ)

    def update(self) -> py_trees.common.Status:
        try:
            mission_id = self.bb.get("mission/id")
        except KeyError:
            mission_id = None

        try:
            session = self._db_session_factory()
            log_event(
                session,
                source=self._source,
                event_type=self._event_type,
                status=self._status,
                node_name=self.name,
                mission_id=mission_id,
            )
            session.close()
        except Exception:
            logger.exception("Failed to log event: %s", self._event_type)

        return py_trees.common.Status.SUCCESS


class ResetBlackboardKeys(py_trees.behaviour.Behaviour):
    """Reset a set of blackboard keys to their default values. Always SUCCESS."""

    def __init__(self, name: str, keys: dict[str, Any]) -> None:
        super().__init__(name)
        self._keys = keys

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        for key in self._keys:
            self.bb.register_key(key=key, access=py_trees.common.Access.WRITE)

    def update(self) -> py_trees.common.Status:
        for key, default in self._keys.items():
            self.bb.set(key, default)
        logger.debug("Reset blackboard keys: %s", list(self._keys.keys()))
        return py_trees.common.Status.SUCCESS
