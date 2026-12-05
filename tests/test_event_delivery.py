from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sismic.clock import SimulatedClock
from sismic.exceptions import CodeEvaluationError
from sismic.interpreter import Interpreter as StockInterpreter
from sismic.io import import_from_yaml
from sysmlc.sysml.loading import load_model

from sysmlc_quake import (
    Interpreter,
    build_statechart,
    build_statechart_artifact,
)
from sysmlc_quake.coordinator import run_to_quiescence
from sysmlc_quake.events import payload_event
from sysmlc_quake.serialize import to_yaml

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
    suffix = "::c" if step else "::b"
    expected_count = 2 if machine == "Parallel" else 1
    assert (
        sum(state.endswith(suffix) for state in interpreter.configuration)
        == expected_count
    )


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
