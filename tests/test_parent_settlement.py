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
from tests import _load_inline_model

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
    notice = next(
        s.event for s in steps if s.event and s.event.name == "Notice"
    )
    assert notice._sysmlc_payload.value == 107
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


@pytest.mark.parametrize(
    ("microstep", "expected"), [(0, []), (1, []), (2, [2])]
)
def test_second_slot_claimant_through_release_is_diagnosed(
    microstep: int, expected: list[int], capsys: pytest.CaptureFixture[str]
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
    assert marks(capsys) == expected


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


@pytest.mark.parametrize("delay", [0, 1])
@pytest.mark.parametrize("extra_parent", [False, True])
def test_full_configuration_cycle_preserves_pending_parent(
    delay: int, extra_parent: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Independent")
    if extra_parent:
        runtime.queue_at(1, 0, "Other")
    runtime.queue_at(1, 0, "Go", "Kick").queue_at(1, delay, "Stop")
    for cap in (2, 4):
        trace, reason = run_to_quiescence(
            {"m": runtime}, runtime.clock, max_steps=cap, until=1
        )
        assert reason == StopReason.STEP_CAP
        assert len(trace) == cap
        assert 1 in runtime.pending_times()
        assert marks(capsys) == []
        assert "stopped" not in runtime.configuration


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


def test_mixed_source_competition_keeps_ordinary_lookahead(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, "A", "Shared", payload_event("Stop", {"id": 7, "want": 19}), "B"
    )
    runtime.clock.time = 0.5
    runtime.execute()
    assert marks(capsys) == [10, 7, 1, 8, 12]
    assert "stopped" not in runtime.configuration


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


@pytest.mark.parametrize("inspect", [True, False])
def test_cancelled_timer_retires_while_a_hold_is_paused(
    inspect: bool,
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
    if inspect:
        assert runtime.pending_times() == (1, 1)
    runtime.execute()
    assert marks(capsys) == [10, 1, 12, 19]


def test_claim_at_release_after_cap(capsys: pytest.CaptureFixture[str]) -> None:
    runtime = machine()
    runtime.queue_at(
        0.5, 0, "B", "Refuse", payload_event("Stop", {"id": 30, "want": 99})
    )
    runtime.clock.time = 0.5
    runtime.execute(max_steps=3)
    assert marks(capsys) == [10, 2]
    runtime.queue_at(*runtime.logical_tag, "Other")
    with pytest.raises(
        ValueError, match="Overlapping retained occurrences for p"
    ):
        runtime.execute()
    assert marks(capsys) == []


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        (("Other", "B", "Stop"), 32),
        (("Stop", "Other", "B"), 32),
        (("Other", "Stop", "B"), 32),
        (("B", "Other", "Stop"), 23),
    ],
)
def test_unrelated_input_keeps_queue_order(
    events: tuple[str, ...], expected: int, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Unrelated")
    runtime.queue_at(0.5, 0, *events)
    runtime.clock.time = 0.5
    runtime.execute()
    assert marks(capsys) == [expected]


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("yaml", [False, True])
def test_tied_send_observes_completed_initial_entry(
    tmp_path: Path, held: bool, yaml: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    parent = (
        "transition first p accept Stop if record(30) == 99 then stopped;"
        if held
        else ""
    )
    model = _load_inline_model(
        tmp_path,
        """package Lag {
        private import ScalarValues::*;
        calc def record { in value : Integer; return : Integer; }
        item def X; item def Y; item def Stop; item def K { attribute id : Integer; }
        state def M {
            port own; attribute observed : Integer := 0;
            entry; then p;
            state p parallel {
                state firstRegion { entry; then a; state a; state b; state c;
                    transition first a accept X then b;
                    transition first b then c;
                }
                state secondRegion { entry; then w; state w;
                    state v { entry; then initialChild; state initialChild; state received;
                        transition first initialChild accept k : K
                            do assign observed := record(k.id) then received;
                    }
                    transition first w accept Y do send new K(id=7) to own then v;
                }
            }
            state stopped;
            PARENT
        }
    }""".replace("PARENT", parent),
    )
    chart = build_statechart(
        model,
        "Lag::M",
        external=[ForeignArtifact(FIXTURE / "settlement_marks.py", "python")],
    )
    runtime = Interpreter(
        import_from_yaml(export_to_yaml(chart)) if yaml else chart
    )
    runtime.execute()
    events = ("X", "Stop", "Y") if held else ("X", "Y")
    runtime.queue_at(0.5, 0, *events, payload_event("K", {"id": 1}))
    runtime.clock.time = 0.5
    steps = runtime.execute()
    assert [
        s.event._sysmlc_payload.id
        for s in steps
        if s.event and s.event.name == "K"
    ] == [1, 7]
    assert marks(capsys) == ([30, 7] if held else [7])
    assert "p::secondRegion::v::received" in runtime.configuration


def test_stale_timer_is_not_admitted_as_a_child_offer(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine(initialize=False)
    runtime.queue_at(0.5, 0, "A")
    runtime.queue_at(1, 0, payload_event("Stop", {"id": 7, "want": 19}), "B")
    runtime.execute()
    runtime.clock.time = 0.5
    runtime.execute()
    assert marks(capsys) == [10, 1]
    runtime.clock.time = 1
    runtime.execute()
    assert marks(capsys) == [12, 19]


@pytest.mark.parametrize("delay", [0, 1])
def test_finite_peer_chain_has_automatic_priority(
    delay: int, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("UnrelatedChain")
    runtime.queue_at(1, 0, "Go").queue_at(1, delay, "Stop")
    runtime.clock.time = 1
    runtime.execute()
    assert marks(capsys) == [156]


@pytest.mark.parametrize("order", [("B", "Stop"), ("Stop", "B")])
def test_sibling_change_observes_tied_write(
    order: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Change")
    runtime.queue_at(1, 0, *order)
    runtime.clock.time = 1
    runtime.execute()
    assert marks(capsys) == [5]


def test_parent_timer_competes_by_declaration(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("ParentTimer")
    runtime.queue_at(1, 0, "B", "Stop")
    runtime.clock.time = 1
    runtime.execute()
    assert marks(capsys) == [0]
    assert "timeout" in runtime.configuration


def test_two_actual_claimants_precede_mixed_bypass(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("MixedLow")
    runtime.queue_at(1, 0, "Stop", "Shared", "Stop")
    runtime.clock.time = 1
    with pytest.raises(
        ValueError, match="Overlapping retained occurrences for p"
    ):
        runtime.execute()
    assert marks(capsys) == []


def test_parent_alternative_outranks_mixed_fallback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("MixedLow")
    runtime.queue_at(1, 0, "Stop", "Shared")
    runtime.clock.time = 1
    runtime.execute()
    assert marks(capsys) == [30, 1, 40]
    assert "stopped" in runtime.configuration


def test_two_successive_parent_inputs_during_selected_chain(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("BusyOverlap")
    runtime.queue_at(1, 0, "B").queue_at(1, 1, "Stop").queue_at(1, 2, "Stop")
    runtime.clock.time = 1
    runtime.execute(max_steps=2)
    assert "p::y" in runtime.configuration
    with pytest.raises(
        ValueError, match="Overlapping retained occurrences for p"
    ):
        runtime.execute_once()
    assert marks(capsys) == []


@pytest.mark.parametrize("yaml", [False, True])
@pytest.mark.parametrize("quit_pending", [False, True])
@pytest.mark.parametrize("earlier", ["Mix", "Kill"])
def test_other_pending_parent_preserves_child_tie(
    yaml: bool,
    quit_pending: bool,
    earlier: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Missed", yaml=yaml)
    runtime.queue_at(1, 0, "X", earlier).queue_at(1, 1, "Halt", "C")
    if quit_pending:
        runtime.queue_at(1, 2, "Quit")
    runtime.clock.time = 1
    events = [s.event.name for s in runtime.execute() if s.event]
    assert events == ["X", earlier, "C", "Halt"] + (
        ["Quit"] if quit_pending else []
    )
    expected = ([30] if earlier == "Kill" else []) + [52]
    assert marks(capsys) == expected + ([72] if quit_pending else [])


@pytest.mark.parametrize("mixed_at", [None, 1, 2])
def test_busy_overlap_precedes_competitor_bypass(
    mixed_at: int | None, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Asym")
    runtime.queue_at(1, 0, "X")
    for pos in (1, 2):
        runtime.queue_at(1, pos, *(["Mix"] if mixed_at == pos else []), "Kill")
    runtime.clock.time = 1
    with pytest.raises(
        ValueError, match="Overlapping retained occurrences for p"
    ):
        runtime.execute()
    assert marks(capsys) == []


@pytest.mark.parametrize("reenter", [False, True])
def test_finished_claim_does_not_collide_with_later_activation_or_input(
    reenter: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = machine("Asym")
    activation = runtime.activation_tag("p")
    runtime.queue_at(1, 0, "Kill", *(["Reset"] if reenter else []))
    runtime.queue_at(2, 0, "X").queue_at(2, 1, "Mix", "Kill")
    runtime.clock.time = 2
    runtime.execute()
    assert (runtime.activation_tag("p") != activation) == reenter
    assert marks(capsys) == ([] if reenter else [30]) + [1, 40, 30]


def test_busy_rescan_preserves_original_bypass(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Persist")
    runtime.queue_at(1, 0, "Mix", "X", "Kill", "C", "Halt")
    runtime.clock.time = 1
    events = [s.event.name for s in runtime.execute() if s.event]
    assert events == ["Mix", "X", "Kill", "C", "Halt"]
    assert marks(capsys) == [1, 40, 30, 52]


@pytest.mark.parametrize(("fresh", "read"), [("Quit", 72), ("Halt", 52)])
def test_new_parent_after_cap_does_not_readmit_an_earlier_parent(
    fresh: str,
    read: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Missed")
    runtime.queue_at(1, 0, "Mix", "Halt")
    runtime.clock.time = 1
    runtime.execute(max_steps=1)
    assert runtime.logical_tag == (1, 0)
    # Halt had no child offer at its admission boundary. The fresh parent
    # sees C while the earlier Halt retains its ordinary queue position.
    runtime.queue_at(1, 0, fresh, "C")
    assert [s.event.name for s in runtime.execute() if s.event] == [
        "Halt",
        "C",
        fresh,
    ]
    assert marks(capsys) == [50, read]


@pytest.mark.parametrize("yaml", [False, True])
@pytest.mark.parametrize(
    ("model", "offers", "selected", "reads"),
    [
        ("OneTickMissed", ("C",), ["C"], [72]),
        ("TickMissed", ("Halt", "C"), ["C", "Halt"], [52, 72]),
    ],
)
def test_retired_front_timers_during_parent_hold(
    model: str,
    offers: tuple[str, ...],
    selected: list[str],
    reads: list[int],
    yaml: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine(model, yaml=yaml, initialize=False)
    # Entry arms the timers after X and E have been queued at the same tag.
    runtime.queue_at(1, 0, "X", "E").queue_at(1, 1, *offers).queue_at(
        1, 2, "Quit"
    )
    runtime.execute()
    runtime.clock.time = 1
    assert [s.event.name for s in runtime.execute() if s.event] == [
        "X",
        "E",
        *selected,
        "Quit",
    ]
    assert marks(capsys) == reads


def test_new_child_offer_and_claimant_after_cap(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Missed")
    runtime.queue_at(1, 0, "Mix", "Halt", "C")
    runtime.clock.time = 1
    assert [s.event.name for s in runtime.execute(max_steps=1) if s.event] == [
        "Mix"
    ]
    assert runtime.logical_tag == (1, 0)
    runtime.queue_at(1, 0, "Halt", "C")
    with pytest.raises(
        ValueError, match="Overlapping retained occurrences for g::right::q"
    ):
        runtime.execute()
    assert marks(capsys) == []


def test_fresh_claim_during_reentry_chain(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Regen")
    initial = runtime.activation_tag("p")
    runtime.queue_at(1, 0, "Kill", "Reset").queue_at(1, 2, "Kill")
    runtime.clock.time = 1
    assert [s.event.name for s in runtime.execute() if s.event] == [
        "Reset",
        "Kill",
        "Kill",
    ]
    assert runtime.activation_tag("p") != initial
    assert marks(capsys) == [30]


def test_declined_claim_releases_capacity_at_same_source(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Asym")
    runtime.queue_at(1, 0, "X", "Kill").queue_at(2, 0, "Mix", "Kill")
    runtime.clock.time = 2
    assert [s.event.name for s in runtime.execute() if s.event] == [
        "X",
        "Kill",
        "Mix",
        "Kill",
    ]
    assert marks(capsys) == [30, 1, 40, 30]


def test_mixed_competitor_preserves_capacity_during_independent_work(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = machine("Indep")
    runtime.queue_at(1, 0, "X", "Mix", "Kill").queue_at(1, 1, "Kill")
    runtime.clock.time = 1
    with pytest.raises(
        ValueError, match="Overlapping retained occurrences for g::left::p"
    ):
        runtime.execute()
    assert marks(capsys) == []
