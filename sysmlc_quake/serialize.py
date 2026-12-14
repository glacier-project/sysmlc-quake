from __future__ import annotations

from dataclasses import asdict
from io import StringIO
from typing import TYPE_CHECKING

from ruamel.yaml import YAML
from sismic.io import export_to_plantuml, export_to_yaml
from sismic.io.datadict import export_to_dict

if TYPE_CHECKING:
    from sismic.model import Statechart

    from sysmlc_quake.parts import QuakePartSystem


SYSTEM_VERSION = 1


def to_yaml(statechart: Statechart) -> str:
    """Serialize a sismic statechart to YAML."""
    return str(export_to_yaml(statechart))


def to_plantuml(statechart: Statechart) -> str:
    """Serialize a sismic statechart to a PlantUML diagram."""
    return str(export_to_plantuml(statechart))


def dump_yaml(data: object) -> str:
    """Encode a Quake document or an embedded Sismic chart as YAML."""
    stream = StringIO()
    yaml = YAML(typ="safe", pure=True)
    yaml.default_flow_style = False
    yaml.sort_base_mapping_type_on_output = False
    yaml.dump(data, stream)
    return stream.getvalue()


def system_to_yaml(system: QuakePartSystem) -> str:
    """Embed the charts in instance scheduling order alongside their routes."""
    return dump_yaml(
        {
            "quake_system": {
                "version": SYSTEM_VERSION,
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
