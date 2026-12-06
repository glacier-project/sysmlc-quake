from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sismic.io import export_to_yaml, import_from_yaml
from sysmlc.sysml.foreign_artifact.base import ForeignArtifact
from sysmlc.sysml.loading import load_model

from sysmlc_quake import build_statechart
from sysmlc_quake.events import payload_event
from sysmlc_quake.runtime import Interpreter

if TYPE_CHECKING:
    from sismic.model import MetaEvent, MicroStep

FIXTURE = Path(__file__).parent / "fixtures" / "effect-order"
ESCAPE = [3, 36, 361, 3612, 36124, 361245, 3612457]

# Each action appends one digit to `trace` and prints the result. The
# fixture's comments define the digits; the effect is always 3, or 6 in the
# parallel machines.


def machine(name: str, yaml: bool) -> Interpreter:
    chart = build_statechart(
        load_model(FIXTURE),
        f"EffectOrder::{name}",
        external=[ForeignArtifact(FIXTURE / "effect_order_marks.py", "python")],
    )
    if yaml:
        chart = import_from_yaml(export_to_yaml(chart))
    runtime = Interpreter(chart)
    runtime.execute()
    return runtime


@pytest.fixture(autouse=True)
def marks_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(FIXTURE)


def marks(capsys: pytest.CaptureFixture[str]) -> list[int]:
    return [
        int(line[5:])
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("READ ")
    ]


def deliver(
    runtime: Interpreter, time: float, *events: object
) -> list[MicroStep]:
    runtime.queue_at(time, 0, *events)
    runtime.clock.time = time
    return [step for macro in runtime.execute() for step in macro.steps]


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize(
    ("name", "initial", "expected", "target"),
    [
        # The machine owns the transition: the effect may precede or follow
        # c's exit; the profile runs it next to its source.
        ("MachineOwned", [], [1, 13, 132, 1324], "t"),
        # c owns the transition, so its effect must finish before c exits.
        ("CompositeOwned", [], [1, 13, 132, 1324], "t"),
        # The same rule holds two levels deep, whichever state owns it.
        ("DeepMachine", [], [1, 13, 135, 1352, 13524], "t"),
        ("DeepMiddle", [], [1, 13, 135, 1352, 13524], "t"),
        ("DeepInner", [], [1, 13, 135, 1352, 13524], "t"),
        # A composite source exits with its active substate first.
        ("CompositeSource", [], [1, 15, 153, 1532, 15324], "t"),
        # An ancestor target exits after the effect and is entered afresh.
        ("AncestorMachine", [7], [71, 713, 7132, 71327], "c::a"),
        ("AncestorOwned", [7], [71, 713, 7132, 71327], "c::a"),
    ],
)
def test_effect_runs_after_source_exits_and_before_enclosing_exits(
    name: str,
    initial: list[int],
    expected: list[int],
    target: str,
    yaml: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine(name, yaml)
    assert marks(capsys) == initial
    deliver(runtime, 1, "Go")
    assert marks(capsys) == expected
    assert runtime.context["trace"] == expected[-1]
    assert target in runtime.configuration


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize(
    ("name", "initial", "expected", "target"),
    [
        # No exit lies outside the source subtree: the order is unchanged.
        ("ParentDeparture", [], [1, 12, 123, 1234], "t"),
        # c declares a transition from itself: its exit still comes first.
        ("SelfDeclared", [], [1, 12, 123, 1234], "t"),
        ("SiblingMachine", [], [1, 13, 134], "c::b"),
        ("SiblingOwned", [], [1, 13, 134], "c::b"),
        ("Flat", [], [1, 13, 134], "t"),
        ("SelfMachine", [6], [61, 613, 6136], "c::a"),
    ],
)
def test_transitions_without_enclosing_exits_keep_their_order(
    name: str,
    initial: list[int],
    expected: list[int],
    target: str,
    yaml: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine(name, yaml)
    assert marks(capsys) == initial
    deliver(runtime, 1, "Go")
    assert marks(capsys) == expected
    assert target in runtime.configuration


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize("value", [3, 9])
def test_effect_reads_the_trigger_payload(
    value: int, yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Payload", yaml)
    deliver(runtime, 1, payload_event("Pay", {"v": value}))
    assert marks(capsys) == [
        1,
        10 + value,
        100 + value * 10 + 2,
        1004 + 100 * value + 20,
    ]


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_guard_is_read_once_before_any_exit(
    yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Guarded", yaml)
    steps = deliver(runtime, 1, "Try")
    # A false guard selects nothing: no exit, effect or entry runs.
    assert marks(capsys) == [8]
    assert all(step.transition is None for step in steps)
    assert runtime.context["trace"] == 0
    assert "c::a" in runtime.configuration
    deliver(runtime, 2, "Go")
    assert marks(capsys) == [7, 1, 13, 132, 1324]
    assert "t" in runtime.configuration


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_effect_sends_are_queued_before_enclosing_exit_sends(
    yaml: bool,
) -> None:
    runtime = machine("SendOrder", yaml)
    steps = deliver(runtime, 1, "Go")
    step = next(step for step in steps if step.transition is not None)
    assert [event._sysmlc_payload.v for event in step.sent_events] == [3, 2]
    assert runtime.context["got1"] == 3
    assert runtime.context["got2"] == 2
    assert "t3" in runtime.configuration


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_step_and_notifications_follow_execution_order(yaml: bool) -> None:
    runtime = machine("MachineOwned", yaml)
    notices: list[tuple[str, str]] = []

    def listen(event: MetaEvent) -> None:
        if event.name in ("state exited", "state entered"):
            notices.append((event.name, event.state))
        elif event.name == "transition processed":
            notices.append((event.name, event.source))

    runtime.attach(listen)
    [step] = [s for s in deliver(runtime, 1, "Go") if s.transition]
    assert step.event is not None and step.event.name == "Go"
    assert step.exited_states == ["c::a", "c"]
    assert step.entered_states == ["t"]
    assert notices == [
        ("state exited", "c::a"),
        ("transition processed", "c::a"),
        ("state exited", "c"),
        ("state entered", "t"),
    ]


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize("name", ["RegionOwned", "RegionMachine"])
def test_escape_effect_follows_its_source_exit(
    name: str, yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine(name, yaml)
    deliver(runtime, 1, "Halt")
    # The source exits, then the effect runs. The first region, the
    # declaring region r2 and the parallel state p then exit in regional
    # order, before the target entry.
    assert marks(capsys) == ESCAPE
    assert "q" in runtime.configuration


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize("name", ["RegionOwned", "RegionMachine"])
@pytest.mark.parametrize("tied", [False, True], ids=["later", "tied"])
def test_finished_region_exits_before_the_escape(
    name: str, tied: bool, yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine(name, yaml)
    if tied:
        deliver(runtime, 1, "Finish", "Halt")
    else:
        deliver(runtime, 1, "Finish")
        assert marks(capsys) == [1, 12]
        deliver(runtime, 2, "Halt")
    expected = [123, 1236, 12364, 123645, 1236457]
    assert marks(capsys) == ([1, 12, *expected] if tied else expected)
    assert "q" in runtime.configuration


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize("name", ["RegionOwned", "RegionMachine"])
@pytest.mark.parametrize("inputs", [("Stop", "Halt"), ("Halt", "Stop")])
def test_child_escape_settles_before_a_tied_parent_input(
    name: str,
    inputs: tuple[str, ...],
    yaml: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine(name, yaml)
    deliver(runtime, 1, *inputs)
    # The escape leaves p, so the parent's guard is never read.
    assert marks(capsys) == ESCAPE
    assert "q" in runtime.configuration
