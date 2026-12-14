from __future__ import annotations

from dataclasses import asdict
from io import StringIO
from typing import TYPE_CHECKING

from ruamel.yaml import YAML
from sismic.io import export_to_plantuml, export_to_yaml, import_from_yaml
from sismic.io.datadict import export_to_dict

from sysmlc_quake.coordinator import LoadedRoute, LoadedSystem

if TYPE_CHECKING:
    from sismic.model import Statechart

    from sysmlc_quake.parts import QuakePartSystem


_SYSTEM_VERSION = 1


def to_yaml(statechart: Statechart) -> str:
    """Serialize a sismic statechart to YAML."""
    return str(export_to_yaml(statechart))


def to_plantuml(statechart: Statechart) -> str:
    """Serialize a sismic statechart to a PlantUML diagram."""
    return str(export_to_plantuml(statechart))


def _dump_yaml(data: object) -> str:
    """Encode a Quake document or an embedded Sismic chart as YAML."""
    stream = StringIO()
    yaml = YAML(typ="safe", pure=True)
    yaml.default_flow_style = False
    yaml.sort_base_mapping_type_on_output = False
    yaml.dump(data, stream)
    return stream.getvalue()


def system_to_yaml(system: QuakePartSystem) -> str:
    """Embed the charts in instance scheduling order alongside their routes."""
    return _dump_yaml(
        {
            "quake_system": {
                "version": _SYSTEM_VERSION,
                "name": system.name,
                "instances": [
                    {
                        **asdict(instance),
                        **export_to_dict(system.statecharts[instance.name]),
                    }
                    for instance in system.instances
                ],
                "routes": [asdict(route) for route in system.routes],
            }
        }
    )


def from_yaml(text: str) -> Statechart | LoadedSystem:
    """Load a single Sismic chart or a connected Quake system from YAML.

    Args:
        text: Contents of a generated YAML file.

    Returns:
        A statechart or the system's ordered charts and signal routes.

    Raises:
        YAMLError: If the input is malformed YAML.
        ValueError: If the document or system structure is invalid.
        StatechartError: If Sismic rejects a statechart.
    """
    data = YAML(typ="safe", pure=True).load(text)
    if not isinstance(data, dict):
        raise ValueError("expected a YAML mapping")
    if "quake_system" not in data:
        return import_from_yaml(text=text)
    if len(data) != 1:
        raise ValueError("quake_system must be the only top-level key")
    return _load_system(data["quake_system"])


def _load_system(system: object) -> LoadedSystem:
    """Restore a versioned system and validate each embedded Sismic chart."""
    if not isinstance(system, dict):
        raise ValueError("expected a quake_system mapping")
    version = system.get("version")
    if type(version) is not int or version != _SYSTEM_VERSION:
        raise ValueError(f"unsupported quake_system version {version!r}")
    if not isinstance(system.get("name"), str) or not system["name"]:
        raise ValueError("quake_system requires a name")
    instances = system.get("instances")
    routes = system.get("routes")
    if not isinstance(instances, list) or not instances:
        raise ValueError("quake_system requires a nonempty instances list")
    if not isinstance(routes, list):
        raise ValueError("quake_system requires a routes list")

    charts: dict[str, Statechart] = {}
    for instance in instances:
        if not isinstance(instance, dict) or "statechart" not in instance:
            raise ValueError("each instance requires a statechart")
        name = instance.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"invalid instance name {name!r}")
        if name in charts:
            raise ValueError(f"duplicate instance {name!r}")
        # Sismic 1.6 validates schemas only through its YAML loader.
        charts[name] = import_from_yaml(
            text=_dump_yaml({"statechart": instance["statechart"]})
        )

    try:
        edges = tuple(LoadedRoute(**route) for route in routes)
    except TypeError as error:
        raise ValueError("invalid signal route fields") from error
    for edge in edges:
        if not all(
            isinstance(value, str)
            for value in (
                edge.source,
                edge.target,
                edge.source_port,
                edge.signal,
            )
        ) or (
            edge.target_port is not None
            and not isinstance(edge.target_port, str)
        ):
            raise ValueError(f"invalid route {edge}")
        if edge.source not in charts or edge.target not in charts:
            raise ValueError(f"unknown instance in route {edge}")
    return LoadedSystem(charts, edges)
