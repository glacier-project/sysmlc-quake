"""Initial entry of the regions of a Quake parallel state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sismic.model import CompoundState, MicroStep

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from sismic.model import Statechart


def ordered_initial_step(
    chart: Statechart,
    active: Collection[str],
    region_children: Mapping[str, Sequence[str]],
    completed_parents: Collection[str] = (),
) -> MicroStep | None:
    """Choose one initial entry under an active parallel state.

    Enter all direct regions together so their own entry actions run first.
    For competing initial descents, the first divergent region in their
    ancestry determines which entry runs next. Sismic applies each step,
    including state activation, contracts, sends and timer arming.

    Args:
        chart: The executing statechart.
        active: State names in the current configuration.
        region_children: Direct region names in source order for each
            parallel state.
        completed_parents: Active parallel states whose regions all exited.

    Returns:
        An initial entry step, or `None` to delegate stabilization to Sismic.
    """
    root = chart.root
    if root is None or root not in active:
        return None

    # Visit active subtrees in declaration order. A compound state has
    # at most one active child, so its sibling order is immaterial.
    pending = [(root, False)]
    while pending:
        name, in_region = pending.pop()
        regions = region_children.get(name)
        children = regions if regions is not None else chart.children_for(name)
        active_children = [child for child in children if child in active]
        if active_children:
            pending.extend(
                (child, in_region or regions is not None)
                for child in reversed(active_children)
            )
        elif regions and name not in completed_parents:
            return MicroStep(entered_states=list(regions))
        elif in_region:
            state = chart.state_for(name)
            if isinstance(state, CompoundState) and state.initial:
                return MicroStep(entered_states=[state.initial])
    return None
