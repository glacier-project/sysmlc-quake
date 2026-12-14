"""Quake execution and compilation APIs."""

from importlib import import_module
from typing import TYPE_CHECKING

from sysmlc_quake.events import payload_event
from sysmlc_quake.runtime import Interpreter
from sysmlc_quake.runtime_metadata import PAYLOAD_DATA_KEY

if TYPE_CHECKING:
    from sysmlc.codegen.structured import GeneratedPythonModule

    from sysmlc_quake.artifacts import QuakeStatechartArtifact
    from sysmlc_quake.builder import build_statechart, build_statechart_artifact
    from sysmlc_quake.codegen import SismicCodeGen
    from sysmlc_quake.parts import QuakePartSystem, build_part_system

# Keep the original public imports available without loading the SysML
# frontend when Python initializes this package for artifact execution.
_COMPILER_EXPORTS = {
    "GeneratedPythonModule": "sysmlc.codegen.structured",
    "QuakeStatechartArtifact": "sysmlc_quake.artifacts",
    "build_statechart": "sysmlc_quake.builder",
    "build_statechart_artifact": "sysmlc_quake.builder",
    "SismicCodeGen": "sysmlc_quake.codegen",
    "QuakePartSystem": "sysmlc_quake.parts",
    "build_part_system": "sysmlc_quake.parts",
}


def __getattr__(name: str) -> object:
    if name not in _COMPILER_EXPORTS:
        raise AttributeError(name)
    return getattr(import_module(_COMPILER_EXPORTS[name]), name)


__all__ = [
    "PAYLOAD_DATA_KEY",
    "GeneratedPythonModule",
    "Interpreter",
    "QuakePartSystem",
    "QuakeStatechartArtifact",
    "SismicCodeGen",
    "build_part_system",
    "build_statechart",
    "build_statechart_artifact",
    "payload_event",
]
