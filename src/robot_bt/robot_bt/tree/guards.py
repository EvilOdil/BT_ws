"""Guard/condition behaviours that check blackboard flags.

These are the first children in each subtree's sequence, gating whether
the subtree should execute based on MQTT commands received.
"""

from __future__ import annotations

import py_trees


class CheckBlackboardFlag(py_trees.behaviour.Behaviour):
    """Returns SUCCESS if a blackboard key is truthy, FAILURE otherwise."""

    def __init__(self, name: str, key: str) -> None:
        super().__init__(name)
        self._key = key

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key=self._key, access=py_trees.common.Access.READ)

    def update(self) -> py_trees.common.Status:
        try:
            if self.bb.get(self._key):
                return py_trees.common.Status.SUCCESS
        except KeyError:
            pass
        return py_trees.common.Status.FAILURE


class WaitForBlackboardFlag(py_trees.behaviour.Behaviour):
    """Returns RUNNING until a blackboard key becomes truthy, then SUCCESS."""

    def __init__(self, name: str, key: str) -> None:
        super().__init__(name)
        self._key = key

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(key=self._key, access=py_trees.common.Access.READ)

    def update(self) -> py_trees.common.Status:
        try:
            if self.bb.get(self._key):
                return py_trees.common.Status.SUCCESS
        except KeyError:
            pass
        return py_trees.common.Status.RUNNING


class CheckAbortRequested(py_trees.behaviour.Behaviour):
    """Returns FAILURE if abort is requested (used as EternalGuard condition).

    Inverting the logic: SUCCESS means continue, FAILURE means abort.
    """

    def __init__(self, name: str = "CheckAbort") -> None:
        super().__init__(name)

    def setup(self, **kwargs) -> None:
        self.bb = self.attach_blackboard_client()
        self.bb.register_key(
            key="mission/abort_requested", access=py_trees.common.Access.READ
        )

    def update(self) -> py_trees.common.Status:
        try:
            if self.bb.get("mission/abort_requested"):
                return py_trees.common.Status.FAILURE
        except KeyError:
            pass
        return py_trees.common.Status.SUCCESS
