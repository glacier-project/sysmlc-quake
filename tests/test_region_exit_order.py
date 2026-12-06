from __future__ import annotations

from pathlib import Path

import pytest
from sismic.interpreter import Interpreter as SismicInterpreter
from sismic.io import export_to_yaml, import_from_yaml
from sysmlc.sysml.foreign_artifact.base import ForeignArtifact
from sysmlc.sysml.loading import load_model

from sysmlc_quake import build_statechart
from sysmlc_quake.coordinator import StopReason, run_to_quiescence
from sysmlc_quake.events import payload_event
from sysmlc_quake.runtime import Interpreter

FIXTURE = Path(__file__).parent / "fixtures" / "region-exit"


class SismicExitOrder(Interpreter):
    """Quake runtime that keeps Sismic's own transition exit order."""

    _create_steps = SismicInterpreter._create_steps


def machine(
    name: str, yaml: bool, runtime: type[Interpreter] = Interpreter
) -> Interpreter:
    chart = build_statechart(
        load_model(FIXTURE),
        f"RegionExit::{name}",
        external=[ForeignArtifact(FIXTURE / "region_exit_marks.py", "python")],
    )
    if yaml:
        chart = import_from_yaml(export_to_yaml(chart))
    interpreter = runtime(chart)
    interpreter.execute()
    return interpreter


@pytest.fixture(autouse=True)
def marks_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(FIXTURE)


def marks(capsys: pytest.CaptureFixture[str]) -> list[int]:
    return [
        int(line[5:])
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("READ ")
    ]


def deliver(runtime: Interpreter, time: float, *events: object) -> list[str]:
    """Deliver events at a later time and return the transition exits."""
    runtime.queue_at(time, 0, *events)
    runtime.clock.time = time
    return [
        name
        for macro in runtime.execute()
        for step in macro.steps
        if step.transition is not None
        for name in step.exited_states
    ]


def stop(code: int) -> object:
    return payload_event("Stop", {"code": code})


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize(
    ("name", "exits", "reads"),
    [
        (
            "Declared",
            ["p::r1::a", "p::r1", "p::r2::b", "p::r2", "p"],
            [0, 1, 2, 3, 24, 245, 245, 245],
        ),
        (
            "Swapped",
            ["p::r2::b", "p::r2", "p::r1::a", "p::r1", "p"],
            [0, 3, 4, 1, 42, 425, 425, 425],
        ),
        (
            "Renamed",
            ["p::zeta::za", "p::zeta", "p::alpha::ab", "p::alpha", "p"],
            [0, 1, 2, 3, 24, 245, 245, 245],
        ),
    ],
)
def test_parent_departure_exits_regions_in_declaration_order(
    name: str,
    exits: list[str],
    reads: list[int],
    yaml: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine(name, yaml)
    # A false guard is read once and leaves every state active.
    assert deliver(runtime, 1, stop(1)) == []
    assert marks(capsys) == [1]
    assert "p" in runtime.configuration
    # The true guard reads the shared value once, before any exit. Each
    # region exits innermost first before the next declared region; the
    # effect and target entry observe all exit writes.
    assert deliver(runtime, 2, stop(0)) == exits
    assert marks(capsys) == reads
    assert runtime.context["seen"] == runtime.context["entered"] == reads[-1]
    assert set(runtime.configuration) == {"q", name}


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_nested_parallel_exits_in_regional_post_order(
    yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Nested", yaml)
    assert deliver(runtime, 1, "Halt") == [
        "p::r1::n::n1::x",
        "p::r1::n::n1",
        "p::r1::n::n2::y",
        "p::r1::n::n2",
        "p::r1::n",
        "p::r1",
        "p::r2::b",
        "p::r2",
        "p",
    ]
    assert marks(capsys) == [
        1,
        12,
        123,
        1234,
        12345,
        123456,
        1234567,
        12345678,
        123456789,
    ]


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_inner_parallel_departure_keeps_outer_regions(
    yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Nested", yaml)
    assert deliver(runtime, 1, "Go") == [
        "p::r1::n::n1::x",
        "p::r1::n::n1",
        "p::r1::n::n2::y",
        "p::r1::n::n2",
        "p::r1::n",
    ]
    assert marks(capsys) == [1, 12, 123, 1234, 12345]
    assert {"p", "p::r1::c", "p::r2::b"} <= set(runtime.configuration)
    assert deliver(runtime, 2, "Halt") == [
        "p::r1::c",
        "p::r1",
        "p::r2::b",
        "p::r2",
        "p",
    ]
    assert marks(capsys) == [123456, 1234567, 12345678, 123456789]


FIRST_HALT = [34, 341, 3412, 34125, 341256, 3412567, 3412567, 0]
SECOND_HALT = [0, 1, 12, 123, 1234, 12345, 123456, 1234567, 1234567, 0]


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_completed_region_exits_once_and_reentry_is_fresh(
    yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Completion", yaml)
    # The second region finishes naturally and exits at once.
    assert deliver(runtime, 1, "Go") == ["p::r2::b"]
    assert marks(capsys) == [3, 34]
    assert "p::r2" not in runtime.configuration
    # The departure interrupts the waiting regions and skips the finished
    # one. Reentry activates every region again.
    assert deliver(runtime, 2, "Halt") == [
        "p::r1::a",
        "p::r1",
        "p::r3::c",
        "p::r3",
        "p",
    ]
    assert marks(capsys) == FIRST_HALT
    assert deliver(runtime, 3, "Back") == ["q"]
    assert deliver(runtime, 4, "Halt") == [
        "p::r1::a",
        "p::r1",
        "p::r2::b",
        "p::r2",
        "p::r3::c",
        "p::r3",
        "p",
    ]
    assert marks(capsys) == SECOND_HALT


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize("cap", [None, 1, 2])
def test_settled_parent_departure_keeps_region_order(
    cap: int | None, yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Completion", yaml)
    # Halt is queued first, but the tied child input settles before it.
    runtime.queue_at(1, 0, "Halt", "Go")
    if cap is None:
        runtime.clock.time = 1
        runtime.execute()
    else:
        for _ in range(20):
            _, reason = run_to_quiescence(
                {"m": runtime}, runtime.clock, max_steps=cap, until=1
            )
            if reason != StopReason.STEP_CAP:
                break
        else:
            pytest.fail("The tied child input did not settle")
    assert marks(capsys) == [3, 34, *FIRST_HALT]
    assert "q" in runtime.configuration


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_exit_sends_follow_exit_order(
    yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Sends", yaml)
    # The two Ping receptions then leave q and q2.
    assert deliver(runtime, 1, "Halt") == [
        "p::r1::a",
        "p::r1",
        "p::r2::b",
        "p::r2",
        "p",
        "q",
        "q2",
    ]
    assert marks(capsys) == [2, 4]
    assert runtime.context["seen"] == 4
    assert "q3" in runtime.configuration


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_escape_exits_its_source_first(
    yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Escape", yaml)
    # The source in the second region exits with its active substate
    # first; the remaining states then exit in regional order. The second
    # region declares the escape, so its effect reads the trace before that
    # region exits.
    assert deliver(runtime, 1, "Halt") == [
        "p::r2::b::bb",
        "p::r2::b",
        "p::r1::a",
        "p::r1",
        "p::r2",
        "p",
    ]
    assert marks(capsys) == [1, 12, 123, 1234, 12345, 123456]
    assert runtime.context["seen"] == 12


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_transition_inside_a_region_exits_only_its_source(
    yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Escape", yaml)
    assert deliver(runtime, 1, "Next") == ["p::r1::a"]
    assert marks(capsys) == [3, 3]
    assert {"p", "p::r1::a2", "p::r2::b::bb"} <= set(runtime.configuration)


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
def test_nested_source_chain_runs_its_effect_before_the_parent_exit(
    yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Chain", yaml)
    # The machine declares the transition, so SysML leaves the effect's
    # place relative to c's exit open; the effect runs next to its source.
    assert deliver(runtime, 1, "Halt") == ["c::a", "c"]
    assert marks(capsys) == [1, 13, 132, 132]


@pytest.mark.parametrize("yaml", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize(
    ("name", "events"),
    [
        ("Declared", [stop(0)]),
        ("Nested", ["Go", "Halt"]),
        ("Completion", ["Go", "Halt", "Back", "Halt"]),
        ("Escape", ["Halt"]),
        ("Chain", ["Halt"]),
    ],
)
def test_ordering_preserves_each_selected_exit_set(
    name: str, events: list[object], yaml: bool
) -> None:
    ordered = machine(name, yaml)
    reference = machine(name, yaml, SismicExitOrder)
    for time, event in enumerate(events, start=1):
        exits = deliver(ordered, time, event)
        expected = deliver(reference, time, event)
        assert sorted(exits) == sorted(expected)
        assert len(set(exits)) == len(exits)
        assert ordered.configuration == reference.configuration
