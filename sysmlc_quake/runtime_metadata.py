"""The serialized contract between Quake artifacts and their executor."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from sismic.model import OrthogonalState

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sismic.model import Statechart

# Context name of the injected part-system router: render_send emits
# calls to it, the coordinator binds one per interpreter.
ROUTER_CONTEXT_KEY = "_sysmlc_route"

# Kwarg on a time trigger's reminder event carrying the (source state,
# counter variable) pair its guard checks: the builder emits it, the
# coordinator reads it to purge stale reminders.
TICK_METADATA_KEY = "_sysmlc_tick"

# Kwarg the part-system router stamps on every delivered event: the simple
# name of the receiving port. An accepter with ``via <port>`` guards on it;
# an event without the stamp (queued outside a part system) matches any port.
VIA_DATA_KEY = "_sysmlc_via"

# Sismic event-data key carrying a data-bearing signal's generated payload
# object. Modeled fields live on that object, never beside Sismic's own
# ``name``/``data``/``delay`` event attributes.
PAYLOAD_DATA_KEY = "_sysmlc_payload"

COMPLETIONS = "_sysmlc_quake_completions"
RUNTIME_CONTEXT_KEY = "_sysmlc_quake_runtime"
_PREFIX = "# sysmlc-quake-runtime: "


def runtime_preamble(
    *,
    region_children: Mapping[str, Sequence[str]] | None = None,
    completion_offers: bool = False,
) -> str:
    """Return portable metadata and a guard requiring the Quake executor.

    Args:
        region_children: Children in declaration order, keyed by parallel
            parent name.
        completion_offers: Whether the chart uses the executor's completion set.

    Returns:
        Python preamble text preserved by Sismic YAML serialization.
    """
    metadata = {
        "version": 2 if completion_offers else 1,
        "region_children": dict(region_children or {}),
    }
    return "\n".join(
        (
            _PREFIX + json.dumps(metadata, sort_keys=True),
            f"if not locals().get({RUNTIME_CONTEXT_KEY!r}, False):",
            "    raise RuntimeError('This artifact requires '",
            "                       'sysmlc_quake.runtime.Interpreter')",
        )
    )


def read_runtime_metadata(statechart: Statechart) -> dict[str, Any]:
    """Read and validate the runtime contract from a serialized statechart.

    Args:
        statechart: The generated or Sismic-imported statechart.

    Returns:
        The versioned runtime metadata.

    Raises:
        ValueError: If metadata is missing, malformed or unsupported.
    """
    records = [
        line[len(_PREFIX) :]
        for line in (statechart.preamble or "").splitlines()
        if line.startswith(_PREFIX)
    ]
    if len(records) != 1:
        raise ValueError("Expected one Quake runtime metadata record")
    data = json.loads(records[0])
    if not isinstance(data, dict) or data.get("version") not in (1, 2):
        raise ValueError("Unsupported Quake runtime metadata version")
    children = data.get("region_children")
    if not isinstance(children, dict) or any(
        not isinstance(parent, str)
        or not isinstance(names, list)
        or any(not isinstance(name, str) for name in names)
        for parent, names in children.items()
    ):
        raise ValueError("Invalid Quake parallel child metadata")
    expected = {
        name: sorted(statechart.children_for(name))
        for name in statechart.states
        if isinstance(statechart.state_for(name), OrthogonalState)
    }
    if {
        parent: sorted(names) for parent, names in children.items()
    } != expected:
        raise ValueError(
            "Invalid region declaration order. Rebuild the Quake artifact."
        )
    return data
