from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sismic.clock import SimulatedClock
from sismic.exceptions import CodeEvaluationError, NonDeterminismError
from sismic.interpreter import Interpreter as StockInterpreter
from sismic.io import import_from_yaml
from sismic.model import Event, Statechart, Transition
from sysmlc.sysml.foreign_artifact.base import ForeignArtifact
from sysmlc.sysml.loading import load_model

from sysmlc_quake import (
    Interpreter,
    build_statechart,
    build_statechart_artifact,
)
from sysmlc_quake.coordinator import StopReason, run_to_quiescence
from sysmlc_quake.events import payload_event
from sysmlc_quake.runtime_metadata import runtime_preamble
from sysmlc_quake.serialize import to_yaml
from tests import _load_inline_model

if TYPE_CHECKING:
    import syside

FIXTURE = Path(__file__).parent / "fixtures" / "event-delivery"


@pytest.fixture(scope="module")
def model() -> syside.Model:
    return load_model(FIXTURE)


def start(
    model: syside.Model, machine: str, path: str = "artifact"
) -> tuple[Interpreter, SimulatedClock]:
    artifact = build_statechart_artifact(model, f"Delivery::{machine}")
    if artifact.types_module:
        artifact.types_module.install()
    chart = artifact.statechart
    if path == "public_builder":
        chart = build_statechart(model, f"Delivery::{machine}")
    elif path == "yaml":
        chart = import_from_yaml(text=to_yaml(chart))
    clock = SimulatedClock()
    return Interpreter(chart, clock=clock), clock


@pytest.mark.parametrize("path", ["artifact", "public_builder", "yaml"])
@pytest.mark.parametrize(
    ("machine", "time", "microstep", "expected"),
    [
        ("Boundary", 0.999, 0, "b"),
        ("Boundary", 1, 0, "b"),
        ("Boundary", 1, 1, "c"),
        ("Boundary", 1.001, 0, "c"),
        ("TimerFirst", 1, 0, "b"),
        ("SignalFirst", 1, 0, "d"),
        ("FalseTimerFirst", 1, 0, "d"),
        ("FalseSignalFirst", 1, 0, "b"),
        ("TimerFirst", 0.999, 0, "d"),
        ("SignalFirst", 1, 1, "c"),
        ("Startup", 0, 0, "c"),
    ],
)
def test_arrival_contract(
    model: syside.Model,
    path: str,
    machine: str,
    time: float,
    microstep: int,
    expected: str,
) -> None:
    interpreter, clock = start(model, machine, path)
    interpreter.queue_at(time, microstep, "Go")
    trace, _ = run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == [machine, expected]
    assert trace
    if machine == "Boundary":
        assert "b" in [
            state for step in trace for state in step.step.entered_states
        ]


@pytest.mark.parametrize("machine", ["SelfExit", "SelfEffect", "SelfEntry"])
@pytest.mark.parametrize("path", ["artifact", "yaml"])
def test_send_phase(model: syside.Model, machine: str, path: str) -> None:
    interpreter, clock = start(model, machine, path)
    interpreter.queue_at(1, 0, "Ext", "Go")
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == [machine, "c"]
    # Exit/effect send arrives with B activation; entry send arrives later.
    expected_step = 3 if machine == "SelfEntry" else 2
    assert interpreter.activation_tag("c") == (1, expected_step)
    assert clock.time == 1


@pytest.mark.parametrize(
    ("machine", "stop_step", "expected"),
    [
        ("SelfGoFirst", 1, "c"),
        ("SelfStopFirst", 1, "d"),
        ("SelfStopFirst", 0, "c"),
        ("SelfStopFirst", 2, "c"),
    ],
)
def test_self_external_competition(
    model: syside.Model, machine: str, stop_step: int, expected: str
) -> None:
    interpreter, clock = start(model, machine)
    interpreter.queue_at(1, 0, "Ext")
    interpreter.queue_at(1, stop_step, "Stop")
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == [machine, expected]


def test_payload_is_sampled_at_send(model: syside.Model) -> None:
    interpreter, clock = start(model, "Payload", "yaml")
    interpreter.queue_at(0, 0, "Ext", payload_event("Data", {"value": 7}))
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == ["Payload", "verified"]
    assert interpreter.context["received"] == 42
    assert interpreter.context["sourceValue"] == 99
    assert clock.time == 0


def test_arrival_cannot_target_reentry(model: syside.Model) -> None:
    interpreter, clock = start(model, "Reentry")
    interpreter.queue_at(0, 0, "Reset", "Go")
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == ["Reentry", "a"]
    interpreter.queue_at(0, 1, "Go")
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == ["Reentry", "d"]


def test_reentry_replaces_timer(model: syside.Model) -> None:
    interpreter, clock = start(model, "TimerReplacement")
    interpreter.queue_at(0.5, 0, "Reset")
    run_to_quiescence({"m": interpreter}, clock, until=1)
    assert interpreter.configuration == ["TimerReplacement", "a"]
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == ["TimerReplacement", "b"]
    assert clock.time == 1.5


def test_declined_event_is_discarded(model: syside.Model) -> None:
    interpreter, clock = start(model, "Declined")
    interpreter.queue("Go")
    run_to_quiescence({"m": interpreter}, clock)
    interpreter.context["ready"] = True
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == ["Declined", "a"]
    interpreter.queue("Go")
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == ["Declined", "b"]


def test_fifo_is_ordered_not_a_tie(model: syside.Model) -> None:
    interpreter, clock = start(model, "Reentry")
    interpreter.queue("Reset", "Go")
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == ["Reentry", "d"]
    assert clock.time == 0


@pytest.mark.parametrize("machine", ["Nested", "Parallel"])
@pytest.mark.parametrize("step", [0, 1])
def test_nested_activation_boundary(
    model: syside.Model, machine: str, step: int
) -> None:
    interpreter, clock = start(model, machine, "yaml")
    interpreter.queue_at(1, step, "Go")
    run_to_quiescence({"m": interpreter}, clock)
    leaf = "c" if step else "b"
    if machine == "Parallel":
        assert f"p::left::{leaf}" in interpreter.configuration
        assert "p::right::b" in interpreter.configuration
    else:
        assert f"p::{leaf}" in interpreter.configuration


def test_unordered_payload_collision_is_explicit(model: syside.Model) -> None:
    interpreter, clock = start(model, "Startup")
    interpreter.queue_at(0, 0, "Go", "Go")
    with pytest.raises(ValueError, match="Unordered simultaneous payloads"):
        run_to_quiescence({"m": interpreter}, clock)


def test_independent_sources_keep_dispatch_guard_timing(
    model: syside.Model,
) -> None:
    interpreter, clock = start(model, "ParallelGuard")
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.context["ready"] is True
    assert "p::left::b" in interpreter.configuration
    assert "p::right::b" in interpreter.configuration


def test_stock_execution_fails_clearly(model: syside.Model) -> None:
    chart = build_statechart(model, "Delivery::Boundary")
    with pytest.raises(
        CodeEvaluationError, match=r"sysmlc_quake\.runtime\.Interpreter"
    ):
        StockInterpreter(import_from_yaml(text=to_yaml(chart)))


@pytest.mark.parametrize("path", ["artifact", "yaml"])
@pytest.mark.parametrize("signals", [("ExtL", "ExtR"), ("ExtR", "ExtL")])
def test_independent_parallel_sends_share_delivery_tag(
    model: syside.Model, path: str, signals: tuple[str, str]
) -> None:
    interpreter, clock = start(model, "ParallelSend", path)
    interpreter.queue_at(1, 0, *signals)
    interpreter.queue_at(1, 1, "StopL", "StopR")
    run_to_quiescence({"m": interpreter}, clock)
    assert "p::left::c" in interpreter.configuration
    assert "p::right::c" in interpreter.configuration
    assert interpreter.activation_tag("p::left::c") == (1, 2)
    assert interpreter.activation_tag("p::right::c") == (1, 2)


@pytest.mark.parametrize("tag", [(-1, 0), (float("inf"), 0), (0, -1), (0, 0.5)])
def test_invalid_arrival_position_is_rejected(
    model: syside.Model, tag: tuple[float, int]
) -> None:
    interpreter, _ = start(model, "Startup")
    with pytest.raises(ValueError, match="Arrival must not precede"):
        interpreter.queue_at(*tag, "Go")


def test_arrival_cannot_be_added_before_executed_position(
    model: syside.Model,
) -> None:
    interpreter, clock = start(model, "Startup")
    interpreter.queue_at(0, 0, "Go")
    run_to_quiescence({"m": interpreter}, clock)
    with pytest.raises(ValueError, match="Arrival must not precede"):
        interpreter.queue_at(0, 0, "Go")


@pytest.mark.parametrize(
    "preamble",
    [
        "",
        runtime_preamble() + "\n" + runtime_preamble(),
        runtime_preamble().replace('"version": 1', '"version": 999'),
        runtime_preamble().replace(
            '"region_children": {}', '"region_children": []'
        ),
    ],
)
def test_incompatible_artifact_is_rejected(preamble: str) -> None:
    with pytest.raises(ValueError, match=r"[Mm]etadata"):
        Interpreter(Statechart("Incompatible", preamble=preamble))


@pytest.mark.parametrize("path", ["artifact", "public_builder", "yaml"])
@pytest.mark.parametrize("offering", ["now", "delay", "explicit"])
@pytest.mark.parametrize("horizon", [1.5, 2, 3])
def test_coarse_clock_preserves_arrival_eligibility(
    model: syside.Model, path: str, offering: str, horizon: float
) -> None:
    interpreter, clock = start(model, "Boundary", path)
    interpreter.execute()
    arrival = horizon if offering == "now" else 1.5
    if offering == "delay":
        interpreter.queue(Event("Go", delay=arrival))
    elif offering == "explicit":
        interpreter.queue_at(arrival, 0, "Go")
    clock.time = horizon
    if offering == "now":
        interpreter.queue("Go")
    trace = interpreter.execute()
    assert interpreter.configuration == ["Boundary", "c"]
    assert interpreter.activation_tag("b") == (1, 1)
    assert interpreter.activation_tag("c") == (arrival, 1)
    assert [step.time for step in trace] == [1, arrival]
    assert clock.time == horizon


@pytest.mark.parametrize("path", ["artifact", "yaml"])
@pytest.mark.parametrize("precise", [False, True])
def test_catch_up_settles_automatic_work_and_arms_chained_timer(
    model: syside.Model, path: str, precise: bool
) -> None:
    chart = build_statechart(model, "Delivery::TimerChain")
    # Sismic's documented action context exposes time. Observe each entry
    # and guard without introducing a target-specific SysML expression.
    for name in ("a", "b", "c", "d"):
        state = chart.state_for(name)
        state.on_entry = (state.on_entry or "") + (
            f"\nobserved.append(('{name}', time))"
        )
    for transition in chart.transitions:
        if transition.source == "c":
            transition.guard = f"({transition.guard}) and time == 1.5"
    if path == "yaml":
        chart = import_from_yaml(text=to_yaml(chart))
    clock = SimulatedClock()
    observed: list[tuple[str, float]] = []
    interpreter = Interpreter(
        chart, clock=clock, initial_context={"observed": observed}
    )
    trace = []
    # Coarse execution deliberately delays even startup initialization.
    for horizon in [0, 1, 1.5, 3] if precise else [3]:
        clock.time = horizon
        trace.extend(interpreter.execute())
        assert clock.time == horizon
    assert observed == [("a", 0), ("b", 1), ("c", 1), ("d", 1.5)]
    assert interpreter.configuration == ["TimerChain", "d"]
    assert interpreter.activation_tag("c") == (1, 2)
    assert interpreter.activation_tag("d") == (1.5, 1)
    assert [step.time for step in trace] == [0, 1, 1, 1.5]
    assert interpreter.time == 3


@pytest.mark.parametrize("machine", ["NestedEntrySends", "NestedSameSignal"])
@pytest.mark.parametrize("path", ["artifact", "yaml"])
def test_parent_and_initial_child_sends_keep_execution_order(
    model: syside.Model, machine: str, path: str
) -> None:
    interpreter, clock = start(model, machine, path)
    interpreter.queue_at(1, 0, "Ext")
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == [machine, "p", "p::e"]
    assert interpreter.activation_tag("p::e") == (1, 3)


@pytest.mark.parametrize("path", ["artifact", "yaml"])
def test_only_accepting_region_sends_at_its_delivery_step(
    model: syside.Model, path: str
) -> None:
    interpreter, clock = start(model, "SharedEventRegions", path)
    interpreter.queue_at(1, 0, "Ext")
    interpreter.queue_at(1, 1, "Stop")
    run_to_quiescence({"m": interpreter}, clock)
    assert "p::left::c" in interpreter.configuration
    assert "p::right::a" in interpreter.configuration
    assert interpreter.activation_tag("p::left::c") == (1, 2)


@pytest.mark.parametrize("roundtrip", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize(
    ("regions", "disabled", "accepted"),
    [
        (("left", "right"), (), "left"),
        (("right", "left"), (), "right"),
        (("left", "right"), ("left",), "right"),
        (("left", "right"), ("left", "right"), "parent"),
    ],
)
def test_first_eligible_region_accepts_each_arrival(
    tmp_path: Path,
    regions: tuple[str, str],
    disabled: tuple[str, ...],
    accepted: str,
    roundtrip: bool,
) -> None:
    declarations = "".join(
        f"""state {region} {{
            entry; then waiting; state waiting; state received;
            transition first waiting accept Go
                {"if false" if region in disabled else ""} then received;
        }}"""
        for region in regions
    )
    model = _load_inline_model(
        tmp_path,
        f"""package Delivery {{ item def Go;
            state def M {{
                entry; then p; state p parallel {{ {declarations} }}
                state finished; transition first p accept Go then finished;
            }}
        }}""",
    )
    chart = build_statechart(model, "Delivery::M")
    if roundtrip:
        chart = import_from_yaml(text=to_yaml(chart))
    runtime = Interpreter(chart)
    runtime.execute()
    runtime.queue("Go").execute()
    if accepted == "parent":
        assert runtime.configuration == ["M", "finished"]
        return
    for region in regions:
        leaf = "received" if region == accepted else "waiting"
        assert f"p::{region}::{leaf}" in runtime.configuration
    if not disabled:
        runtime.queue("Go").execute()
        for region in regions:
            assert f"p::{region}::received" in runtime.configuration


@pytest.mark.parametrize("roundtrip", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize(
    ("first_target", "second_target", "first_enabled", "expected", "reads"),
    [
        ("q", "r", True, ["M", "q"], [1]),
        ("q", "p.alpha.b2", True, ["M", "q"], [1]),
        (
            "p.zeta.a2",
            "r",
            True,
            ["M", "p", "p::alpha", "p::zeta", "p::alpha::b", "p::zeta::a2"],
            [1],
        ),
        ("p.zeta.a2", "r", False, ["M", "r"], [1, 2]),
    ],
)
def test_regional_offer_stops_at_the_first_accepting_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    roundtrip: bool,
    first_target: str,
    second_target: str,
    first_enabled: bool,
    expected: list[str],
    reads: list[int],
) -> None:
    model = _load_inline_model(
        tmp_path,
        f"""package Escape {{
            private import ScalarValues::*;
            calc def observe {{ in tag : Integer; return : Integer; }}
            item def Go;
            state def M {{
                entry; then p;
                state p parallel {{
                    state zeta {{ entry; then a; state a; state a2; }}
                    state alpha {{ entry; then b; state b; state b2; }}
                }}
                state q; state r;
                transition first p.zeta.a accept Go
                    if observe(1) == {int(first_enabled)} then {first_target};
                transition first p.alpha.b accept Go
                    if observe(2) == 2 then {second_target};
            }}
        }}""",
    )
    support = tmp_path / "regional_guards.py"
    support.write_text(
        "def observe(tag: int) -> int:\n    print(tag)\n    return tag\n"
    )
    monkeypatch.syspath_prepend(tmp_path)
    chart = build_statechart(
        model, "Escape::M", external=[ForeignArtifact(support, "python")]
    )
    if roundtrip:
        chart = import_from_yaml(text=to_yaml(chart))
    runtime = Interpreter(chart)
    runtime.execute()
    runtime.queue("Go").execute()
    assert runtime.configuration == expected
    assert capsys.readouterr().out.splitlines() == [str(tag) for tag in reads]


def test_regional_selection_preserves_same_source_ambiguity(
    model: syside.Model,
) -> None:
    chart = build_statechart(model, "Delivery::SharedEventRegions")
    original = next(t for t in chart.transitions if t.source == "p::left::a")
    chart.add_transition(
        Transition(
            original.source,
            "p::left::d",
            event=original.event,
            priority=original.priority,
        )
    )
    runtime = Interpreter(import_from_yaml(text=to_yaml(chart)))
    runtime.execute()
    with pytest.raises(NonDeterminismError):
        runtime.queue("Ext").execute()


def test_tied_alternative_reserves_its_source_before_regional_selection(
    tmp_path: Path,
) -> None:
    model = _load_inline_model(
        tmp_path,
        """package Tie {
            item def Go; item def Alternate;
            state def M {
                entry; then p;
                state p parallel {
                    state firstRegion { entry; then a; state a; state a2; }
                    state secondRegion { entry; then b; state b; }
                }
                state q; state r;
                transition first p.firstRegion.a accept Alternate then p.firstRegion.a2;
                transition first p.firstRegion.a accept Go then q;
                transition first p.secondRegion.b accept Go then r;
            }
        }""",
    )
    runtime = Interpreter(build_statechart(model, "Tie::M"))
    runtime.execute()
    runtime.queue_at(1, 0, "Go", "Alternate")
    runtime.clock.time = 1
    runtime.execute()
    assert runtime.configuration == ["M", "r"]


def test_next_event_time_skips_stale_head_and_keeps_later_arrival(
    model: syside.Model,
) -> None:
    interpreter, clock = start(model, "TimerReplacement")
    interpreter.execute()
    interpreter.queue_at(0.5, 0, "Reset")
    clock.time = 0.5
    interpreter.execute()
    interpreter.queue_at(2, 0, "Go")
    assert interpreter.next_event_time() == 1.5
    assert interpreter.pending_times() == (1.5, 2)


def test_false_guard_tied_inputs_are_discarded_before_later_enabled_input(
    model: syside.Model,
) -> None:
    interpreter, clock = start(model, "FalseSignalFirst")
    interpreter.queue_at(1, 0, *("Go" for _ in range(20)))
    run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == ["FalseSignalFirst", "b"]


def test_boundary_work_counts_toward_cap_and_can_resume(
    model: syside.Model,
) -> None:
    interpreter, clock = start(model, "TimerChain")
    interpreter.execute()
    for expected in ("b", "c"):
        steps, reason = run_to_quiescence(
            {"m": interpreter}, clock, until=1, max_steps=1
        )
        assert reason == StopReason.STEP_CAP
        assert len(steps) == 1
        assert steps[0].step.time == 1
        assert interpreter.configuration == ["TimerChain", expected]
    steps, reason = run_to_quiescence({"m": interpreter}, clock, until=1)
    assert reason == StopReason.TIME_BOUND
    assert steps == ()
    assert clock.time == interpreter.time == 1


def test_step_cap_continuation_does_not_authorize_an_external_clock_jump(
    model: syside.Model,
) -> None:
    interpreter, clock = start(model, "TimerChain")
    _, reason = run_to_quiescence({"m": interpreter}, clock, max_steps=1)
    assert reason == StopReason.STEP_CAP
    before = interpreter.configuration
    clock.time = 3
    with pytest.raises(ValueError, match="requires a synchronized clock"):
        run_to_quiescence({"m": interpreter}, clock)
    assert interpreter.configuration == before
