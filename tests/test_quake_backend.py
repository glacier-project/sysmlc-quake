from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from ruamel.yaml import YAML
from sysmlc.backends import OutputOptions, discover_backends
from sysmlc.errors import SerializationError
from sysmlc.sysml.loading import load_model
from sysmlc_models.sm_examples import SM_EXAMPLES_DIR

from sysmlc_quake.artifacts import QuakeStatechartArtifact
from sysmlc_quake.backend import QuakeBackend
from sysmlc_quake.parts import QuakePartSystem

if TYPE_CHECKING:
    from pathlib import Path

    import syside

SM01_DIR = SM_EXAMPLES_DIR / "sm01-helloworld"
PART01_DIR = SM_EXAMPLES_DIR / "part01-two-parts"
MACHINE_QN = "SM01::Machine"


@pytest.fixture(scope="module")
def backend() -> QuakeBackend:
    return QuakeBackend()


@pytest.fixture(scope="module")
def model() -> syside.Model:
    return load_model(SM01_DIR)


@pytest.fixture(scope="module")
def artifact(
    backend: QuakeBackend, model: syside.Model
) -> QuakeStatechartArtifact:
    result = backend.build(model, MACHINE_QN)
    assert isinstance(result, QuakeStatechartArtifact)
    return result


def test_build_returns_named_statechart(
    artifact: QuakeStatechartArtifact,
) -> None:
    assert artifact.statechart.name == "Machine"


def test_serialize_yaml(
    backend: QuakeBackend, artifact: QuakeStatechartArtifact
) -> None:
    text = backend.serialize(artifact, "yaml")
    assert "statechart:" in text
    assert "idle" in text


def test_serialize_plantuml(
    backend: QuakeBackend, artifact: QuakeStatechartArtifact
) -> None:
    assert "@startuml" in backend.serialize(artifact, "plantuml")


def test_serialize_rejects_unknown_format(
    backend: QuakeBackend, artifact: QuakeStatechartArtifact
) -> None:
    with pytest.raises(SerializationError):
        backend.serialize(artifact, "json")


def test_write_defaults_to_all_formats_creating_output_dir(
    backend: QuakeBackend,
    artifact: QuakeStatechartArtifact,
    tmp_path: Path,
) -> None:
    nested = tmp_path / "a" / "b"
    written = backend.write(artifact, OutputOptions(output_dir=nested))
    assert sorted(p.name for p in written) == ["Machine.puml", "Machine.yaml"]
    assert "statechart:" in (nested / "Machine.yaml").read_text()
    assert "@startuml" in (nested / "Machine.puml").read_text()


def test_write_single_format_with_basename_override(
    backend: QuakeBackend,
    artifact: QuakeStatechartArtifact,
    tmp_path: Path,
) -> None:
    written = backend.write(
        artifact,
        OutputOptions(
            output_dir=tmp_path, formats=("yaml",), basename="custom"
        ),
    )
    assert [p.name for p in written] == ["custom.yaml"]
    assert not (tmp_path / "custom.puml").exists()


def test_write_part_system_embeds_routes_and_instance_statecharts(
    backend: QuakeBackend, tmp_path: Path
) -> None:
    artifact = backend.build_part(load_model(PART01_DIR), "Part01::pingSystem")
    assert isinstance(artifact, QuakePartSystem)

    written = backend.write(
        artifact,
        OutputOptions(
            output_dir=tmp_path, formats=("yaml",), basename="pingSystem"
        ),
    )

    assert written == [tmp_path / "pingSystem.yaml"]
    assert list(tmp_path.iterdir()) == written
    manifest = YAML(typ="safe").load(written[0])["quake_system"]
    assert manifest["version"] == 1
    assert [i["name"] for i in manifest["instances"]] == ["plant", "tb"]
    assert [i["statechart"]["name"] for i in manifest["instances"]] == [
        "PlantBehavior",
        "TesterBehavior",
    ]
    assert manifest["name"] == "pingSystem"
    assert {
        (
            route["source"],
            route["source_port"],
            route["signal"],
            route["target"],
        )
        for route in manifest["routes"]
    } == {
        ("tb", "commPort", "Ping", "plant"),
        ("plant", "commPort", "Pong", "tb"),
    }

    paths = backend.write(
        artifact, OutputOptions(output_dir=tmp_path, basename="custom")
    )
    assert set(paths) == {
        tmp_path / "custom.yaml",
        tmp_path / "custom" / "plant.puml",
        tmp_path / "custom" / "tb.puml",
    }


def test_summary_reports_counts(
    backend: QuakeBackend, artifact: QuakeStatechartArtifact
) -> None:
    summary = backend.summary(artifact)
    assert "Machine" in summary
    assert "states" in summary
    assert "transitions" in summary


def test_summary_reports_part_system(backend: QuakeBackend) -> None:
    artifact = backend.build_part(load_model(PART01_DIR), "Part01::pingSystem")
    summary = backend.summary(artifact)
    assert "pingSystem" in summary
    assert "2 parts" in summary
    assert "2 routes" in summary


def test_quake_backend_is_discoverable() -> None:
    backends = discover_backends()
    assert "quake" in backends
    assert isinstance(backends["quake"], QuakeBackend)


def test_quake_backend_declares_supported_foreign_artifact_languages() -> None:
    backend = QuakeBackend()

    assert backend.supported_foreign_artifact_languages() == frozenset(
        {"python"}
    )
