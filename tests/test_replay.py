"""Round trips through the compiler and a fresh, runtime-only process."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from ruamel.yaml import YAML
from sysmlc.cli import main
from sysmlc_models.sm_examples import SM_EXAMPLES_DIR

from sysmlc_quake.replay import main as replay
from tests.test_types_module import EXTERNAL_MODEL, PART_MODEL

if TYPE_CHECKING:
    from pathlib import Path


def _run(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("SYSIDE_LICENSE_KEY", None)
    env.pop("SYSIDE_LICENSE_KEY_FILE", None)
    # A cached license must not conceal an accidental compiler import.
    script = """
import sys
sys.modules.update(syside=None, _syside=None, sysmlc=None)
from sysmlc_quake.replay import main
sys.exit(main())
"""
    return subprocess.run(
        [sys.executable, "-c", script, str(path), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_replay_part_system(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    model = str(SM_EXAMPLES_DIR / "part01-two-parts")
    args = [model, "-e", "Part01::pingSystem"]
    assert main(["quake", "build", *args, "-o", str(tmp_path)]) == 0
    capsys.readouterr()
    assert main(["quake", "run", *args]) == 0
    expected = capsys.readouterr().out
    system = tmp_path / "pingSystem.yaml"
    result = _run(system)
    assert result.returncode == 0, result.stderr
    assert result.stdout == expected[expected.index("trace:") :]
    assert "plant: PlantBehavior, idle" in result.stdout
    assert "tb: (final)" in result.stdout
    assert "clock=0.1" in result.stdout

    bounded = _run(system, "--until", "0.05")
    assert bounded.returncode == 0, bounded.stderr
    assert "clock=0.05 status=reached time bound" in bounded.stdout
    assert "tb: (final)" not in bounded.stdout
    inclusive = _run(system, "--until", "0.1")
    assert inclusive.returncode == 0, inclusive.stderr
    assert "tb: (final)" in inclusive.stdout
    limited = _run(system, "--max-steps", "1")
    assert limited.returncode == 1
    assert "step safety cap" in limited.stderr


def test_replay_portless_rig(tmp_path: Path) -> None:
    model = str(SM_EXAMPLES_DIR / "part-multi-exhibit")
    args = [model, "-e", "PartMulti::sys", "-o", str(tmp_path)]
    assert main(["quake", "build", *args]) == 0
    result = _run(tmp_path / "sys.yaml")
    assert result.returncode == 0, result.stderr
    assert "rig.tb: (final)" in result.stdout


def test_replay_generated_payload(tmp_path: Path) -> None:
    (tmp_path / "system.sysml").write_text(PART_MODEL)
    out = tmp_path / "out"
    assert (
        main(
            [
                "quake",
                "build",
                str(tmp_path),
                "-e",
                "TypedPart::system",
                "-o",
                str(out),
            ]
        )
        == 0
    )
    result = _run(out / "system.yaml")
    assert result.returncode == 0, result.stderr
    assert "rx: (final)" in result.stdout
    assert "tx: (final)" in result.stdout


def test_replay_chart_with_external_support(tmp_path: Path) -> None:
    (tmp_path / "machine.sysml").write_text(EXTERNAL_MODEL)
    support = tmp_path / "typed_support.py"
    support.write_text(
        "from TypedRun_Machine_types import Point\n"
        "def shift(value):\n"
        "    assert isinstance(value, Point)\n"
        "    print('shifted', value.x + 1)\n"
        "    return Point(x=value.x + 1)\n"
    )
    out = tmp_path / "out"
    assert (
        main(
            [
                "quake",
                "build",
                str(tmp_path),
                "-e",
                "TypedRun::Machine",
                "--python",
                str(support),
                "-o",
                str(out),
            ]
        )
        == 0
    )
    result = _run(out / "Machine.yaml")
    assert result.returncode == 0, result.stderr
    assert "shifted 2" in result.stdout
    assert "Machine: (final)" in result.stdout
    (out / support.name).write_text("raise RuntimeError('support failed')\n")
    failed = _run(out / "Machine.yaml")
    assert failed.returncode == 1
    assert "support failed" in failed.stderr


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("version", "unsupported quake_system version"),
        ("instances", "nonempty instances"),
        ("routes", "routes list"),
    ],
)
def test_invalid_system(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], field: str, message: str
) -> None:
    path = tmp_path / "broken.yaml"
    system = {"version": 1, "name": "test", "instances": [{}], "routes": []}
    del system[field]
    YAML(typ="safe").dump({"quake_system": system}, path)
    assert replay([str(path)]) == 1
    assert message in capsys.readouterr().err


def test_reject_invalid_routes_and_duplicate_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    model = str(SM_EXAMPLES_DIR / "part01-two-parts")
    assert main(["quake", "build", model, "-o", str(tmp_path)]) == 0
    path = tmp_path / "pingSystem.yaml"
    yaml = YAML(typ="safe", pure=True)
    data = yaml.load(path)
    system = data["quake_system"]
    system["routes"][0]["target"] = "missing"
    yaml.dump(data, path)
    assert replay([str(path)]) == 1
    assert "unknown instance" in capsys.readouterr().err
    system["instances"][1]["name"] = system["instances"][0]["name"]
    yaml.dump(data, path)
    assert replay([str(path)]) == 1
    assert "duplicate instance" in capsys.readouterr().err
