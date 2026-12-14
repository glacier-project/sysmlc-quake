from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, override

from sismic.model import Statechart
from sysmlc.backends.base import Backend, OutputOptions
from sysmlc.errors import SerializationError, UnsupportedConstructError

from sysmlc_quake import runner
from sysmlc_quake.artifacts import QuakeStatechartArtifact
from sysmlc_quake.builder import build_statechart_artifact
from sysmlc_quake.parts import QuakePartSystem, build_part_system
from sysmlc_quake.serialize import system_to_yaml, to_plantuml, to_yaml

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import syside
    from sysmlc.sysml.foreign_artifact.base import ForeignArtifact


class QuakeBackend(Backend):
    """Sismic-statechart backend for SysML state definitions."""

    _EXTENSIONS: ClassVar[dict[str, str]] = {"yaml": "yaml", "plantuml": "puml"}

    def __init__(self) -> None:
        super().__init__(
            name="quake",
            description=(
                "Generate Sismic statecharts from SysML state definitions."
            ),
            formats=(
                ("yaml", "YAML statechart or connected Quake system"),
                ("plantuml", "PlantUML statechart diagram"),
            ),
            foreign_artifact_languages=("python",),
        )

    @override
    def build(
        self,
        model: syside.Model,
        element_qn: str,
        external: list[ForeignArtifact] | None = None,
        strict_extern: bool = False,
    ) -> QuakeStatechartArtifact:
        """Build the Sismic statechart for the given state definition."""
        return build_statechart_artifact(model, element_qn, external=external)

    @override
    def consumes_python_support(self) -> bool:
        """Quake emits Python statechart guards backed by ``--python``."""
        return True

    @override
    def defers_python_support_loading(self) -> bool:
        """Load support only after generated companion modules are installed."""
        return True

    @override
    def build_part(
        self,
        model: syside.Model,
        usage_qn: str,
        *,
        target_options: tuple[tuple[str, str], ...] = (),
        external: list[ForeignArtifact] | None = None,
        strict_extern: bool = False,
    ) -> QuakePartSystem:
        """Build a connected part system for coordinated execution."""
        if target_options:
            raise UnsupportedConstructError(
                "quake part systems do not support LF target options"
            )
        return build_part_system(model, usage_qn, external=external)

    @override
    def run_state_def(
        self,
        model: syside.Model,
        element_qn: str,
        *,
        max_steps: int = 1000,
        until: float | None = None,
        external: list[ForeignArtifact] | None = None,
        load_external: Callable[[], None] | None = None,
    ) -> runner.RunReport:
        """Execute a state definition to quiescence."""
        return runner.run_state_def(
            model,
            element_qn,
            max_steps=max_steps,
            until=until,
            external=external,
            load_external=load_external,
        )

    @override
    def run_part_system(
        self,
        model: syside.Model,
        element_qn: str,
        *,
        max_steps: int = 1000,
        until: float | None = None,
        external: list[ForeignArtifact] | None = None,
        load_external: Callable[[], None] | None = None,
    ) -> runner.RunReport:
        """Execute a connected part system to quiescence."""
        return runner.run_part_system(
            model,
            element_qn,
            max_steps=max_steps,
            until=until,
            external=external,
            load_external=load_external,
        )

    @override
    def serialize(self, artifact: object, fmt: str) -> str:
        """Serialize a chart or a complete system to the requested format."""
        if isinstance(artifact, QuakePartSystem) and fmt == "yaml":
            return system_to_yaml(artifact)
        statechart = _as_statechart(artifact)
        if statechart is None:
            raise SerializationError("expected a sismic Statechart artifact")
        if fmt == "yaml":
            return to_yaml(statechart)
        if fmt == "plantuml":
            return to_plantuml(statechart)
        raise SerializationError(f"unsupported format: {fmt!r}")

    @override
    def write(self, artifact: object, options: OutputOptions) -> list[Path]:
        """Write a quake artifact to disk.

        Each executable has one YAML file. For a system, diagrams are
        written separately for each instance under the system basename.
        """
        if isinstance(artifact, QuakePartSystem):
            basename = options.basename or artifact.name
        else:
            statechart = _as_statechart(artifact)
            if statechart is None:
                raise SerializationError(
                    "expected a quake statechart or part-system artifact"
                )
            basename = options.basename or statechart.name
        options.output_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for fmt in options.formats or tuple(self.formats()):
            if fmt == "plantuml" and isinstance(artifact, QuakePartSystem):
                diagrams = options.output_dir / basename
                diagrams.mkdir(parents=True, exist_ok=True)
                for name, chart in artifact.statecharts.items():
                    path = diagrams / f"{name}.puml"
                    path.write_text(to_plantuml(chart))
                    written.append(path)
                continue
            text = self.serialize(artifact, fmt)
            path = options.output_dir / f"{basename}.{self._EXTENSIONS[fmt]}"
            path.write_text(text)
            written.append(path)
        if (
            isinstance(artifact, (QuakeStatechartArtifact, QuakePartSystem))
            and artifact.types_module is not None
        ):
            written.append(artifact.types_module.write(options.output_dir))
        return written

    @override
    def summary(self, artifact: object) -> str:
        """Return a one-line description of the built statechart."""
        if isinstance(artifact, QuakePartSystem):
            return (
                f"part system {artifact.name!r}: "
                f"{len(artifact.instances)} parts, "
                f"{len(artifact.routes)} routes"
            )
        statechart = _as_statechart(artifact)
        if statechart is None:
            return self.name
        states = len(statechart.states)
        transitions = len(statechart.transitions)
        return (
            f"statechart {statechart.name!r}: "
            f"{states} states, {transitions} transitions"
        )


def _as_statechart(artifact: object) -> Statechart | None:
    """Return the statechart carried by a supported single-machine artifact."""
    if isinstance(artifact, QuakeStatechartArtifact):
        return artifact.statechart
    if isinstance(artifact, Statechart):
        return artifact
    return None
