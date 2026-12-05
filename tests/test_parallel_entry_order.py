from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sismic.exceptions import CodeEvaluationError
from sismic.interpreter import Interpreter as SismicInterpreter
from sismic.io import export_to_yaml, import_from_yaml
from sysmlc.cli import main
from sysmlc.sysml.loading import load_model

from sysmlc_quake import build_statechart
from sysmlc_quake.runner import run_part_system
from sysmlc_quake.runtime import Interpreter
from tests import _load_inline_model

if TYPE_CHECKING:
    import syside

FIXTURE = Path(__file__).parent / "fixtures" / "parallel-entry"


@pytest.fixture(scope="module")
def model() -> syside.Model:
    return load_model(FIXTURE)


@pytest.mark.parametrize("roundtrip", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize("root", [False, True], ids=["nested", "root"])
@pytest.mark.parametrize(
    ("names", "swap", "expected"),
    [
        (("zFirst", "aSecond"), False, 1234),
        (("zFirst", "aSecond"), True, 2143),
        (("aFirst", "zSecond"), False, 1234),
        (("aFirst", "zSecond"), True, 2143),
    ],
    ids=["declared", "swapped", "renamed", "renamed-swapped"],
)
def test_parallel_initialization(
    tmp_path: Path,
    names: tuple[str, str],
    swap: bool,
    expected: int,
    root: bool,
    roundtrip: bool,
) -> None:
    regions = [
        f"""
        state {name} {{
            entry assign sequence := sequence * 10 + {digit};
            then active;
            state active {{
                do assign sequence := sequence * 10 + {digit + 2};
            }}
        }}
        """
        for digit, name in enumerate(names, start=1)
    ]
    if swap:
        regions.reverse()
    body = "".join(regions)
    if not root:
        body = f"entry; then waiting; state waiting parallel {{ {body} }}"
    model = _load_inline_model(
        tmp_path,
        f"""
        package Order {{
            private import ScalarValues::*;
            state def Machine {"parallel" if root else ""} {{
                attribute sequence : Integer := 0;
                {body}
            }}
        }}
        """,
    )
    chart = build_statechart(model, "Order::Machine")
    if roundtrip:
        chart = import_from_yaml(export_to_yaml(chart))
    runtime = Interpreter(chart)
    runtime.execute()
    assert runtime.context["sequence"] == expected


@pytest.mark.parametrize("roundtrip", [False, True], ids=["built", "yaml"])
def test_recursive_entry_sends_and_rearms(
    model: syside.Model, roundtrip: bool
) -> None:
    chart = build_statechart(model, "ParallelEntry::Machine")
    if roundtrip:
        chart = import_from_yaml(export_to_yaml(chart))
    runtime = Interpreter(chart)
    for start, visits in [(0.0, 1), (0.003, 2)]:
        runtime.clock.time = start
        steps = runtime.execute()
        readings = [
            event._sysmlc_payload.value
            for step in steps
            for event in step.sent_events
            if event.name == "Reading"
        ]
        assert readings == [123456]
        assert runtime.context["captured"] == 123456
        assert runtime.context["sequence"] == 123456
        assert runtime.context["visits"] == visits
        runtime.clock.time = start + 0.0009
        runtime.execute()
        assert "working::aSecond::active" in runtime.configuration
        runtime.clock.time = start + 0.001
        runtime.execute()
        assert "working::aSecond::elapsed" in runtime.configuration
        assert (
            "working::zFirst::nested::zInner::monitoring"
            in runtime.configuration
        )
        runtime.clock.time = start + 0.002
        runtime.execute()
        assert "idle" in runtime.configuration


def test_run_parallel_entry_in_part_system(model: syside.Model) -> None:
    report = run_part_system(model, "ParallelEntry::system")
    assert [
        event._sysmlc_payload.value
        for step in report.trace
        for event in step.step.sent_events
        if event.name == "Reading"
    ] == [123456, 123456]


def test_cli_runs_parallel_entry(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["quake", "run", str(FIXTURE), "-e", "ParallelEntry::Machine"])
        == 0
    )
    assert capsys.readouterr().out.count("Reading(value=123456)") == 2


@pytest.mark.parametrize("roundtrip", [False, True], ids=["built", "yaml"])
def test_timer_reads_delay_when_its_owner_enters(
    model: syside.Model, roundtrip: bool
) -> None:
    chart = build_statechart(model, "EntryTimer::Machine")
    if roundtrip:
        chart = import_from_yaml(export_to_yaml(chart))
    runtime = Interpreter(chart)
    runtime.execute()
    runtime.clock.time = 0.0009
    runtime.execute()
    assert "aSecond::waiting" in runtime.configuration
    runtime.clock.time = 0.001
    runtime.execute()
    assert "aSecond::fired" in runtime.configuration


def test_parallel_yaml_requires_quake_executor(model: syside.Model) -> None:
    chart = build_statechart(model, "EntryTimer::Machine")
    artifact = import_from_yaml(export_to_yaml(chart))
    with pytest.raises(
        CodeEvaluationError, match=r"sysmlc_quake\.runtime\.Interpreter"
    ):
        SismicInterpreter(artifact)


def test_parallel_yaml_with_stale_region_names_fails_clearly(
    model: syside.Model,
) -> None:
    chart = build_statechart(model, "EntryTimer::Machine")
    chart.rename_state("zFirst", "renamed")
    artifact = import_from_yaml(export_to_yaml(chart))
    with pytest.raises(ValueError, match="region declaration order"):
        Interpreter(artifact)
