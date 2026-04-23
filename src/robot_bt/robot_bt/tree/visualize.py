"""Behavior tree visualization helpers.

py_trees node statuses map to the visualization as:
  RUNNING → yellow / "*"
  SUCCESS → green  / "o"
  FAILURE → red    / "x"
  INVALID → grey   / "-"   (node has not ticked yet — shown as "idle")
"""

from __future__ import annotations

from pathlib import Path

import py_trees


_IDLE_GLYPH = "[IDLE]"
_STATUS_GLYPH = {
    py_trees.common.Status.RUNNING: "[RUN ]",
    py_trees.common.Status.SUCCESS: "[ OK ]",
    py_trees.common.Status.FAILURE: "[FAIL]",
    py_trees.common.Status.INVALID: _IDLE_GLYPH,
}


def tree_to_string(
    tree: py_trees.trees.BehaviourTree,
    use_unicode: bool = True,
) -> str:
    """Render the current tree + per-node status as a single string.

    Uses py_trees' built-in renderer so RUNNING / SUCCESS / FAILURE are
    color-highlighted in a TTY. Nodes that have never ticked report status
    INVALID, which we relabel as "idle".
    """
    render = py_trees.display.unicode_tree if use_unicode else py_trees.display.ascii_tree
    return render(tree.root, show_status=True)


def print_tree(
    tree: py_trees.trees.BehaviourTree,
    use_unicode: bool = True,
) -> None:
    """Print the tree with status glyphs next to each node."""
    print(tree_to_string(tree, use_unicode=use_unicode))


def status_snapshot(tree: py_trees.trees.BehaviourTree) -> list[tuple[str, str]]:
    """Return `[(indented_node_name, status_label), ...]` for programmatic use."""
    out: list[tuple[str, str]] = []
    for node in tree.root.iterate():
        depth = 0
        parent = node.parent
        while parent is not None:
            depth += 1
            parent = parent.parent
        indent = "  " * depth
        label = _STATUS_GLYPH.get(node.status, _IDLE_GLYPH)
        out.append((f"{indent}{node.name}", label))
    return out


def render_dot(
    tree: py_trees.trees.BehaviourTree,
    name: str = "behavior_tree",
    target_directory: str | Path = ".",
) -> Path:
    """Write a DOT / PNG / SVG snapshot of the tree structure.

    Requires graphviz on the system. Useful for docs; does NOT show runtime
    status — use `print_tree` for live status.
    """
    target = Path(target_directory)
    target.mkdir(parents=True, exist_ok=True)
    py_trees.display.render_dot_tree(
        tree.root, name=name, target_directory=str(target)
    )
    return target / f"{name}.png"


def attach_live_printer(
    tree: py_trees.trees.BehaviourTree,
    use_unicode: bool = True,
    clear_screen: bool = True,
) -> None:
    """Print the tree with statuses after every tick.

    Attaches a post-tick handler; call once after `create_tree()` to enable.
    """

    def _handler(t: py_trees.trees.BehaviourTree) -> None:
        if clear_screen:
            print("\033[2J\033[H", end="")
        print(f"--- tick {t.count} ---")
        print(tree_to_string(t, use_unicode=use_unicode))

    tree.add_post_tick_handler(_handler)
