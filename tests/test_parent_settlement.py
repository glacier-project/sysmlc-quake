from __future__ import annotations

from itertools import permutations
from pathlib import Path

import pytest
from sismic.io import export_to_yaml, import_from_yaml
from sysmlc.sysml.foreign_artifact.base import ForeignArtifact
from sysmlc.sysml.loading import load_model

from sysmlc_quake import build_statechart
from sysmlc_quake.coordinator import StopReason, run_to_quiescence
from sysmlc_quake.events import payload_event
from sysmlc_quake.runtime import Interpreter

FIXTURE = Path(__file__).parent / "fixtures" / "parent-settlement"


def machine(
    name: str = "Parallel", *, yaml: bool = False, initialize: bool = True
) -> Interpreter:
    chart = build_statechart(
        load_model(FIXTURE),
        f"Settlement::{name}",
        external=[ForeignArtifact(FIXTURE / "settlement_marks.py", "python")],
    )
    runtime = Interpreter(
        import_from_yaml(export_to_yaml(chart)) if yaml else chart
    )
    if initialize:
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


@pytest.mark.parametrize("names", list(permutations(("A", "B", "Stop"))))
@pytest.mark.parametrize("yaml", [False, True])
def test_parent_reads_settled_writes_once(
    names: tuple[str, ...], yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine(yaml=yaml)
    stop = payload_event("Stop", {"id": 7, "want": 19})
    runtime.queue_at(0.5, 0, *(stop if n == "Stop" else n for n in names))
    runtime.clock.time = 0.75
    steps = runtime.execute()
    assert marks(capsys) == [10, 1, 12, 19]
    assert [s.event.name for s in steps if s.event] == [
        n for n in names if n != "Stop"
    ] + ["Stop", "Notice"]
    assert "stopped" in runtime.configuration
    assert runtime.activation_tag("stopped") == (0.5, 2)


@pytest.mark.parametrize(
    ("events", "want", "expected", "stopped"),
    [
        (("Refuse", "B"), 32, [10, 2, 32, 21], True),
        (("A", "B"), 99, [10, 1, 12, 42], False),
        (("B",), 32, [2, 32, 21], True),
        (("Begin",), 99, [30, 2], False),
        (("Go", "A"), 99, [2, 10, 21, 51], False),
    ],
)
def test_only_admitted_child_work_delays_stop(
    events: tuple[str, ...],
    want: int,
    expected: list[int],
    stopped: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, payload_event("Stop", {"id": 30, "want": want}), *events
    )
    runtime.clock.time = 0.5
    runtime.execute()
    assert marks(capsys) == expected
    assert ("stopped" in runtime.configuration) == stopped


def test_later_child_waits_behind_retained_parent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, "Go", payload_event("Stop", {"id": 30, "want": 99})
    )
    runtime.queue_at(0.5, 1, "A")
    runtime.clock.time = 0.5
    runtime.execute()
    assert marks(capsys) == [2, 32, 10, 21]


@pytest.mark.parametrize("microstep", [0, 1, 2])
def test_second_slot_claimant_through_release_is_diagnosed(
    microstep: int, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, "Go", payload_event("Stop", {"id": 30, "want": 99})
    )
    runtime.queue_at(0.5, microstep, "Other")
    runtime.clock.time = 0.5
    with pytest.raises(
        ValueError, match="Overlapping retained occurrences for p"
    ):
        runtime.execute()
    assert marks(capsys) in ([], [2])


def test_nested_release_and_old_generation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Nested")
    runtime.queue_at(1, 0, "B", "Stop", "Inner")
    runtime.clock.time = 1
    trace = runtime.execute()
    assert marks(capsys) == [10, 30]
    assert [step.event.name for step in trace if step.event] == [
        "B",
        "Inner",
        "Stop",
    ]
    assert "stopped" in runtime.configuration

    runtime = machine("Nested")
    runtime.queue_at(1, 0, "Stop", "Go")
    runtime.clock.time = 1
    runtime.execute()
    assert marks(capsys) == []
    assert runtime.activation_tag("p") > (1, 0)
    assert "p::sub::warm" in runtime.configuration


@pytest.mark.parametrize("cap", [1, 2])
def test_coordinator_retains_across_inclusive_bounds_and_caps(
    cap: int, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, payload_event("Stop", {"id": 7, "want": 19}), "B", "A"
    )
    _, reason = run_to_quiescence(
        {"m": runtime}, runtime.clock, max_steps=cap, until=0.4
    )
    assert reason == StopReason.TIME_BOUND
    assert marks(capsys) == []
    reads = []
    for _ in range(10):
        _, reason = run_to_quiescence(
            {"m": runtime}, runtime.clock, max_steps=cap, until=0.5
        )
        reads.extend(marks(capsys))
        if reason != StopReason.STEP_CAP:
            break
    else:
        pytest.fail("The finite child inputs did not settle")
    assert reads == [10, 1, 12, 19]
    assert "stopped" in runtime.configuration
    run_to_quiescence({"m": runtime}, runtime.clock, max_steps=cap, until=0.6)
    assert marks(capsys) == []


def test_nonterminating_child_does_not_release_on_step_cap(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Cycle")
    runtime.queue_at(0.5, 0, "Stop", "Go")
    for cap in (1, 2, 4):
        trace, reason = run_to_quiescence(
            {"m": runtime}, runtime.clock, max_steps=cap, until=1
        )
        assert reason == StopReason.STEP_CAP
        assert len(trace) == cap
        assert marks(capsys) == []
    assert runtime.logical_tag == (0.5, 7)


def test_unrelated_automatic_cycle_does_not_hold_parent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Independent")
    runtime.queue_at(1, 0, "Go", "Stop")
    runtime.clock.time = 1
    runtime.execute(max_steps=4)
    assert "stopped" in runtime.configuration
    assert marks(capsys) == [30]


def test_natural_join_invalidates_stop(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, "A", payload_event("Stop", {"id": 7, "want": 19}), "BJoin"
    )
    runtime.clock.time = 0.5
    runtime.execute()
    assert "joined" in runtime.configuration
    assert marks(capsys) == [10, 1, 12]


def test_shared_candidate_lookahead_excludes_held_parent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, "A", "Shared", payload_event("Stop", {"id": 7, "want": 19}), "B"
    )
    runtime.clock.time = 0.5
    runtime.execute()
    assert marks(capsys) == [10, 1, 12, 19]
    assert "stopped" in runtime.configuration


def test_future_tie_freezes_after_automatic_entry(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Nested")
    runtime.queue_at(1, 0, "B")
    runtime.queue_at(1, 2, "Stop", "A")
    runtime.clock.time = 2
    runtime.execute()
    assert marks(capsys) == [40, 30]


def test_uncontended_parent_alternatives_still_use_declaration_priority(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, "Other", payload_event("Stop", {"id": 7, "want": 7})
    )
    runtime.clock.time = 0.5
    steps = runtime.execute()
    assert steps[0].event is not None
    assert steps[0].event.name == "Stop"
    assert marks(capsys)[:2] == [70, 7]


def test_independent_held_parent_can_release_during_peer_cycle(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Independent")
    runtime.queue_at(1, 0, "Other", "Stop", "Go")
    runtime.clock.time = 1
    runtime.execute(max_steps=6)
    assert marks(capsys) == [30]
    assert "stopped" in runtime.configuration


def test_cancelled_timer_retires_while_a_hold_is_paused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine(initialize=False)
    runtime.queue_at(
        1, 0, "A", payload_event("Stop", {"id": 7, "want": 19}), "B"
    )
    runtime.execute()
    runtime.clock.time = 1
    runtime.execute(max_steps=1)
    # A left its timed source. Inspecting pending times also discards its
    # now-obsolete timer, which was originally part of the admitted tie.
    assert runtime.pending_times() == (1, 1)
    runtime.execute()
    assert marks(capsys) == [10, 1, 12, 19]
