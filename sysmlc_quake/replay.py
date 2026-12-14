"""Run trusted Quake YAML statecharts and serialized part systems."""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from ruamel.yaml import YAML
from sismic.io import import_from_yaml

from sysmlc_quake.coordinator import ReplayRoute, ReplaySystem
from sysmlc_quake.runner import run_chart, run_system
from sysmlc_quake.serialize import SYSTEM_VERSION, dump_yaml

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sismic.model import Statechart


def _load_system(system: object) -> ReplaySystem:
    """Restore a versioned system and validate each embedded Sismic chart."""
    if not isinstance(system, dict):
        raise ValueError("expected a quake_system mapping")
    version = system.get("version")
    if type(version) is not int or version != SYSTEM_VERSION:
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
            text=dump_yaml({"statechart": instance["statechart"]})
        )

    try:
        edges = tuple(ReplayRoute(**route) for route in routes)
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
    return ReplaySystem(charts, edges)


def main(argv: Sequence[str] | None = None) -> int:
    """Execute a trusted artifact with its adjacent Python support files.

    Args:
        argv: Arguments excluding the executable name. Defaults to sys.argv.

    Returns:
        Zero on success, one on load or execution failure or step exhaustion.

    Raises:
        SystemExit: For invalid arguments or a help request.
    """
    parser = argparse.ArgumentParser(
        prog="quake-run",
        description="Run trusted Quake artifacts. Charts can execute Python code.",
    )
    parser.add_argument(
        "artifact",
        type=Path,
        help="YAML statechart or connected Quake system",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=1000,
        help="total macro-step cap (default: 1000)",
    )
    parser.add_argument(
        "--until", type=float, help="inclusive time bound in seconds"
    )
    args = parser.parse_args(argv)
    if args.max_steps < 1:
        parser.error("--max-steps must be positive")
    if args.until is not None and (
        not math.isfinite(args.until) or args.until < 0
    ):
        parser.error("--until must be finite and nonnegative")

    path = args.artifact
    original_path = sys.path.copy()
    # Quake writes generated types and external Python modules beside the YAML.
    try:
        if path.is_dir():
            raise ValueError(
                "expected a YAML file; rebuild older system directories with sysmlc quake build"
            )
        sys.path.insert(0, str(path.resolve().parent))
        text = path.read_text()
        data = YAML(typ="safe", pure=True).load(text)
        if not isinstance(data, dict):
            raise ValueError("expected a YAML mapping")
        if "quake_system" in data:
            if len(data) != 1:
                raise ValueError("quake_system must be the only top-level key")
            report = run_system(
                _load_system(data["quake_system"]),
                max_steps=args.max_steps,
                until=args.until,
            )
        else:
            chart = import_from_yaml(text=text)
            report = run_chart(
                chart, max_steps=args.max_steps, until=args.until
            )
    except Exception as error:
        # Chart preambles and external functions can raise arbitrary exceptions.
        print(f"error: {path}: {error}", file=sys.stderr)
        return 1
    finally:
        sys.path[:] = original_path
    print(report.render())
    if report.hit_step_cap:
        print(
            f"error: exceeded the {args.max_steps}-step safety cap",
            file=sys.stderr,
        )
        return 1
    return 0
