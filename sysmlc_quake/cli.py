"""Run trusted Quake YAML statecharts and serialized part systems."""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from sysmlc_quake.coordinator import LoadedSystem
from sysmlc_quake.runner import run_chart, run_system
from sysmlc_quake.serialize import from_yaml

if TYPE_CHECKING:
    from collections.abc import Sequence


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
        artifact = from_yaml(path.read_text())
        if isinstance(artifact, LoadedSystem):
            report = run_system(
                artifact, max_steps=args.max_steps, until=args.until
            )
        else:
            report = run_chart(
                artifact, max_steps=args.max_steps, until=args.until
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
