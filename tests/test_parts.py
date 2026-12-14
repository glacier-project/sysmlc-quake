from __future__ import annotations

from pathlib import Path

import pytest
from ruamel.yaml import YAML
from sysmlc.backends.base import OutputOptions
from sysmlc.errors import UnsupportedConstructError
from sysmlc.sysml.foreign_artifact.base import ForeignArtifact
from sysmlc.sysml.loading import load_model
from sysmlc_models.sm_examples import SM_EXAMPLES_DIR

from sysmlc_quake.backend import QuakeBackend
from sysmlc_quake.coordinator import (
    PartSystemCoordinator,
    StopReason,
    run_to_quiescence,
)
from sysmlc_quake.parts import QuakePartSystem, build_part_system
from tests import _load_inline_model

FIX = SM_EXAMPLES_DIR / "part01-two-parts"
MUX = SM_EXAMPLES_DIR / "part-mux"
MULTI = SM_EXAMPLES_DIR / "part-multi-exhibit"
UNDECLARED_VIA = SM_EXAMPLES_DIR / "part-undeclared-via"
EXTERNAL = SM_EXAMPLES_DIR / "part-external"
EXTERNAL_ARTIFACT = ForeignArtifact(EXTERNAL / "bump.py", "python")
FANIN = Path(__file__).resolve().parent / "fixtures" / "part-fanin"


def test_build_part_system_composes_two_parts() -> None:
    system = build_part_system(load_model(FIX), "Part01::pingSystem")

    assert isinstance(system, QuakePartSystem)
    assert set(system.statecharts) == {"plant", "tb"}
    instances = {
        (node.usage_name, node.definition_name) for node in system.graph.parts
    }
    assert instances == {("plant", "Plant"), ("tb", "Tester")}
    routes = {
        (route.source, route.source_port, route.signal, route.target)
        for route in system.routes
    }
    assert routes == {
        ("tb", "commPort", "Ping", "plant"),
        ("plant", "commPort", "Pong", "tb"),
    }


def test_build_part_system_threads_external_functions() -> None:
    system = build_part_system(
        load_model(EXTERNAL),
        "PartExt::counterSystem",
        external=[EXTERNAL_ARTIFACT],
    )

    counter = system.statecharts["c"]
    assert "from bump import bump" in counter.preamble.splitlines()
    ticking = [t for t in counter.transitions if t.source == "ticking"]
    assert [t.action for t in ticking] == ["x = bump(x)"]


def test_routing_is_port_based_not_name_based() -> None:
    system = build_part_system(load_model(MUX), "PartMux::mux")

    routes = {
        (route.source, route.source_port, route.signal, route.target)
        for route in system.routes
    }
    assert ("hub", "a", "M", "s1") in routes
    assert ("hub", "b", "M", "s2") not in routes


def test_undeclared_via_port_is_rejected() -> None:
    model = load_model(UNDECLARED_VIA)
    with pytest.raises(UnsupportedConstructError, match="does not declare"):
        build_part_system(model, "PartUV::sys")


def test_single_channel_fan_in_is_rejected() -> None:
    model = load_model(FANIN)
    with pytest.raises(UnsupportedConstructError, match="multiplicity"):
        build_part_system(model, "PartFanin::sys")


def test_multi_exhibit_part_runs_its_exhibits_as_a_rig() -> None:
    """Each exhibit is its own machine; signals cross by name."""
    system = build_part_system(load_model(MULTI), "PartMulti::sys")
    assert system.types_module is None or system.types_module.install()
    assert sorted(system.statecharts) == ["rig.plant", "rig.tb"]
    coordinator = PartSystemCoordinator(system)

    coordinator.run(max_steps=50)

    assert coordinator.interpreters["rig.tb"].final


def test_coordinator_routes_without_sender_self_copy() -> None:
    system = build_part_system(load_model(FIX), "Part01::pingSystem")
    coordinator = PartSystemCoordinator(system)

    trace, _ = coordinator.run(max_steps=50)

    consumed = [
        (entry.instance, entry.step.event.name)
        for entry in trace
        if entry.step.event is not None
    ]
    assert ("plant", "Ping") in consumed
    assert ("tb", "Pong") in consumed
    assert ("tb", "Ping") not in consumed
    assert ("plant", "Pong") not in consumed
    assert coordinator.clock.time == 0.1
    assert coordinator.interpreters["tb"].final
    assert coordinator.interpreters["plant"].configuration == [
        "PlantBehavior",
        "idle",
    ]


def test_coordinator_drains_cross_machine_cascade_at_one_time() -> None:
    system = build_part_system(load_model(FIX), "Part01::pingSystem")
    coordinator = PartSystemCoordinator(system)

    trace, _ = coordinator.run(max_steps=50)

    routed_times = [
        entry.step.time
        for entry in trace
        if entry.step.event is not None
        and entry.step.event.name in {"Ping", "Pong"}
    ]
    assert routed_times == [0.1, 0.1]


@pytest.mark.parametrize("started", [False, True])
@pytest.mark.parametrize("jump", [3, 6])
@pytest.mark.parametrize("shared_function", [False, True])
def test_coordinated_clock_jump_is_rejected_before_execution(
    started: bool, jump: float, shared_function: bool
) -> None:
    system = build_part_system(load_model(FIX), "Part01::pingSystem")
    coordinator = PartSystemCoordinator(system)
    if started:
        coordinator.run(until=0)
    before = {
        name: (interpreter.configuration, dict(interpreter.context))
        for name, interpreter in coordinator.interpreters.items()
    }
    notifications = []
    for interpreter in coordinator.interpreters.values():
        interpreter.attach(notifications.append)
    coordinator.clock.time = jump
    with pytest.raises(ValueError, match="requires a synchronized clock"):
        if shared_function:
            run_to_quiescence(coordinator.interpreters, coordinator.clock)
        else:
            coordinator.run()
    assert notifications == []
    assert {
        name: (interpreter.configuration, dict(interpreter.context))
        for name, interpreter in coordinator.interpreters.items()
    } == before


def test_repeated_coordinated_bounds_preserve_routing_chronology() -> None:
    system = build_part_system(load_model(FIX), "Part01::pingSystem")
    coordinator = PartSystemCoordinator(system)
    for bound in (0.025, 0.05):
        _, reason = coordinator.run(until=bound)
        assert reason == StopReason.TIME_BOUND
        assert coordinator.clock.time == bound
        assert all(
            interpreter.time == bound
            for interpreter in coordinator.interpreters.values()
        )
    trace, reason = coordinator.run(until=0.1)
    assert reason == StopReason.QUIESCENT
    assert [
        (row.instance, row.step.event.name, row.step.time)
        for row in trace
        if row.step.event and row.step.event.name in {"Ping", "Pong"}
    ] == [("plant", "Ping", 0.1), ("tb", "Pong", 0.1)]
    assert coordinator.interpreters["tb"].context["verdict"] == 0
    assert coordinator.interpreters["tb"].final


def test_step_cap_resumes_an_incomplete_coordinated_round() -> None:
    system = build_part_system(load_model(FIX), "Part01::pingSystem")
    coordinator = PartSystemCoordinator(system)
    # Put the timed sender first so the cap interrupts the newly advanced
    # round before the receiver has observed that clock reading.
    interpreters = {
        name: coordinator.interpreters[name] for name in ("tb", "plant")
    }
    trace = []
    partial_round = False
    for _ in range(20):
        steps, reason = run_to_quiescence(
            interpreters, coordinator.clock, until=0.1, max_steps=1
        )
        trace.extend(steps)
        if reason != StopReason.STEP_CAP:
            break
        assert len(steps) == 1
        partial_round |= any(
            interpreter.time < coordinator.clock.time
            for interpreter in interpreters.values()
            if not interpreter.final
        )
    else:
        pytest.fail("step-cap continuation did not settle")
    assert partial_round
    assert reason == StopReason.QUIESCENT
    assert interpreters["tb"].context["verdict"] == 0
    assert [
        (row.step.event.name, row.step.time)
        for row in trace
        if row.step.event and row.step.event.name in {"Ping", "Pong"}
    ] == [("Ping", 0.1), ("Pong", 0.1)]


TWINS_MODEL = """
package PkgA {
    state def MotorBehavior {
        entry; then spinning;
        state spinning;
    }
    part def Motor { exhibit state : MotorBehavior; }
}
package PkgB {
    state def MotorBehavior {
        entry; then humming;
        state humming;
    }
    part def Motor { exhibit state : MotorBehavior; }
}
package PartTwins {
    part sys {
        part a : PkgA::Motor;
        part b : PkgB::Motor;
    }
}
"""

SHARED_DEF_MODEL = """
package PartShared {
    state def CounterBehavior {
        entry; then idle;
        state idle;
    }
    part def Counter { exhibit state : CounterBehavior; }
    part sys {
        part a : Counter;
        part b : Counter;
    }
}
"""

ANONYMOUS_MODEL = """
package PartAnon {
    state def Behavior {
        entry; then idle;
        state idle;
    }
    part def A { exhibit state : Behavior; }
    part sys {
        part : A;
        part : A;
    }
}
"""


def test_same_named_defs_get_distinct_statecharts(tmp_path: Path) -> None:
    model = _load_inline_model(tmp_path, TWINS_MODEL)

    system = build_part_system(model, "PartTwins::sys")

    assert system.statecharts["a"] is not system.statecharts["b"]
    assert "spinning" in system.statecharts["a"].states
    assert "humming" not in system.statecharts["a"].states
    assert "humming" in system.statecharts["b"].states


def test_usages_sharing_a_definition_share_one_statechart(
    tmp_path: Path,
) -> None:
    model = _load_inline_model(tmp_path, SHARED_DEF_MODEL)

    system = build_part_system(model, "PartShared::sys")

    assert system.statecharts["a"] is system.statecharts["b"]


def test_duplicate_usage_names_are_rejected(tmp_path: Path) -> None:
    model = _load_inline_model(tmp_path, ANONYMOUS_MODEL)

    with pytest.raises(UnsupportedConstructError, match="uniquely named"):
        build_part_system(model, "PartAnon::sys")


PAYLOAD_COLLISION_MODEL = """
package PartPayload {
    private import ScalarValues::*;

    item def Data {
        attribute signal : Integer;
    }

    state def SenderBehavior {
        attribute current : Integer := 7;
        port outPort;
        entry; then ready;
        state ready;
        transition first ready
            do send new Data(current) via outPort
            then done;
    }
    state def ReceiverBehavior {
        port rxPort;
        entry; then waiting;
        state waiting;
        transition first waiting accept Data via rxPort then done;
    }

    part def Sender { port outPort; exhibit state : SenderBehavior; }
    part def Receiver { port rxPort; exhibit state : ReceiverBehavior; }

    part sys {
        part tx : Sender;
        part rx : Receiver;
        interface tx.outPort to rx.rxPort;
    }
}
"""


def test_route_delivers_payload_named_like_router_params(
    tmp_path: Path,
) -> None:
    # The Data payload attribute is named "signal", clashing with the
    # router closure's own first parameter name.
    model = _load_inline_model(tmp_path, PAYLOAD_COLLISION_MODEL)
    system = build_part_system(model, "PartPayload::sys")
    # Interpreting directly (no runner) makes this test the executing
    # consumer, so it installs the generated types module itself.
    assert system.types_module is not None
    system.types_module.install()
    coordinator = PartSystemCoordinator(system)

    trace, stop_reason = coordinator.run(max_steps=20)

    consumed = [
        (entry.instance, entry.step.event.name)
        for entry in trace
        if entry.step.event is not None
    ]
    assert ("rx", "Data") in consumed
    assert stop_reason is StopReason.FINAL


STALE_TIMER_MODEL = """
package PartStale {
    private import SI::*;

    item def Go;

    state def DriverBehavior {
        port outPort;
        entry; then kick;
        state kick;
        state running;
        transition first kick
            do send new Go() via outPort
            then running;
        transition first running accept after 6 [s] then done;
    }
    state def SleeperBehavior {
        port rxPort;
        entry; then armed;
        state armed;
        state stopped;
        transition first armed accept after 5 [s] then stopped;
        transition first armed accept Go via rxPort then done;
    }

    part def Driver { port outPort; exhibit state : DriverBehavior; }
    part def Sleeper { port rxPort; exhibit state : SleeperBehavior; }

    part sys {
        part driver : Driver;
        part sleeper : Sleeper;
        interface driver.outPort to sleeper.rxPort;
    }
}
"""


MIXED_EXTERNAL_MODEL = """
package PartMixed {
    private import ScalarValues::*;
    private import SI::*;

    calc def bump { in v : Real; return : Real; }

    state def CalcBehavior {
        attribute x : Real := 0.0;
        entry; then ticking;
        state ticking;
        transition first ticking
            accept after 0.1 [s]
            do assign x := PartMixed::bump(x)
            then ticking;
    }
    state def PlainBehavior {
        entry; then idle;
        state idle;
    }

    part def Calc { exhibit state : CalcBehavior; }
    part def Plain { exhibit state : PlainBehavior; }

    part sys {
        part c : Calc;
        part p : Plain;
    }
}
"""


def test_external_import_lands_only_in_parts_that_call_it(
    tmp_path: Path,
) -> None:
    model = _load_inline_model(tmp_path, MIXED_EXTERNAL_MODEL)

    support = tmp_path / "ext.py"
    support.write_text("def bump(value):\n    return value + 1\n")
    system = build_part_system(
        model,
        "PartMixed::sys",
        external=[ForeignArtifact(support, "python")],
    )

    assert (
        "from ext import bump" in system.statecharts["c"].preamble.splitlines()
    )
    assert "from ext" not in system.statecharts["p"].preamble


ABANDONED_TIMER_MODEL = """
package PartAbandon {
    private import SI::*;

    item def Go;

    state def KickerBehavior {
        port outPort;
        entry; then kick;
        state kick;
        state resting;
        transition first kick
            do send new Go() via outPort
            then resting;
    }
    state def SleeperBehavior {
        port rxPort;
        entry; then armed;
        state armed;
        state stopped;
        state idle;
        transition first armed accept after 100 [s] then stopped;
        transition first armed accept Go via rxPort then idle;
    }

    part def Kicker { port outPort; exhibit state : KickerBehavior; }
    part def Sleeper { port rxPort; exhibit state : SleeperBehavior; }

    part sys {
        part k : Kicker;
        part s : Sleeper;
        interface k.outPort to s.rxPort;
    }
}
"""


def test_abandoned_timeout_does_not_hold_the_clock(tmp_path: Path) -> None:
    # The sleeper leaves its timed state at t=0, so its 100s timeout is
    # stale; the system is fully settled at t=0 and the clock must not
    # chase the leftover timeout.
    model = _load_inline_model(tmp_path, ABANDONED_TIMER_MODEL)
    coordinator = PartSystemCoordinator(
        build_part_system(model, "PartAbandon::sys")
    )

    trace, stop_reason = coordinator.run()

    assert stop_reason is StopReason.QUIESCENT
    assert coordinator.clock.time == 0.0
    assert [entry for entry in trace if entry.step.time > 0] == []


def test_abandoned_timeout_is_quiescent_not_time_bound(
    tmp_path: Path,
) -> None:
    # Same system bounded below the stale timeout's time: the honest stop
    # reason is quiescence, not the time bound.
    model = _load_inline_model(tmp_path, ABANDONED_TIMER_MODEL)
    coordinator = PartSystemCoordinator(
        build_part_system(model, "PartAbandon::sys")
    )

    _, stop_reason = coordinator.run(until=10)

    assert stop_reason is StopReason.QUIESCENT


RESTART_TIMER_MODEL = """
package PartRestart {
    private import SI::*;

    item def Kick;

    state def KickerBehavior {
        port outPort;
        entry; then waitToKick;
        state waitToKick;
        state resting;
        transition first waitToKick
            accept after 2 [s]
            do send new Kick() via outPort
            then resting;
    }
    state def WatchBehavior {
        port rxPort;
        entry; then waiting;
        state waiting;
        transition first waiting accept after 10 [s] then done;
        transition first waiting accept Kick via rxPort then waiting;
    }

    part def Kicker { port outPort; exhibit state : KickerBehavior; }
    part def Watch { port rxPort; exhibit state : WatchBehavior; }

    part sys {
        part k : Kicker;
        part w : Watch;
        interface k.outPort to w.rxPort;
    }
}
"""


def test_restarted_timeout_leaves_no_step_at_the_old_deadline(
    tmp_path: Path,
) -> None:
    # The watch arms a 10s timeout at t=0; the kick at t=2 re-enters the
    # state and restarts the wait, so the timeout fires at t=12. The
    # superseded timeout due at t=10 must not surface as a step.
    model = _load_inline_model(tmp_path, RESTART_TIMER_MODEL)
    coordinator = PartSystemCoordinator(
        build_part_system(model, "PartRestart::sys")
    )

    trace, stop_reason = coordinator.run()

    assert stop_reason is StopReason.QUIESCENT
    assert coordinator.clock.time == 12.0
    assert [entry for entry in trace if entry.step.time == 10.0] == []
    assert coordinator.interpreters["w"].final


def test_final_machine_is_not_polled_again(tmp_path: Path) -> None:
    # The sleeper terminates at t=0 with its 5s timer still queued (sismic
    # never cancels delayed events); the driver keeps the system running
    # until t=6, past that stale timer.
    model = _load_inline_model(tmp_path, STALE_TIMER_MODEL)
    coordinator = PartSystemCoordinator(
        build_part_system(model, "PartStale::sys")
    )

    trace, stop_reason = coordinator.run(max_steps=50)

    assert stop_reason is StopReason.FINAL
    assert coordinator.clock.time == 6.0
    sleeper_steps_after_zero = [
        entry
        for entry in trace
        if entry.instance == "sleeper" and entry.step.time > 0
    ]
    assert sleeper_steps_after_zero == []


ACCEPT_VIA_MODEL = """
package PartAcceptVia {
    item def Go;

    state def SenderBehavior {
        port outPort;
        entry; then ready;
        state ready;
        transition first ready do send new Go() via outPort then done;
    }
    state def ReceiverBehavior {
        port rxA;
        port rxB;
        entry; then waiting;
        state waiting;
        state wrong;
        state right;
        transition first waiting accept Go via rxB then wrong;
        transition first waiting accept Go via rxA then right;
    }

    part def Sender { port outPort; exhibit state : SenderBehavior; }
    part def Receiver {
        port rxA;
        port rxB;
        exhibit state : ReceiverBehavior;
    }

    part sys {
        part tx : Sender;
        part rx : Receiver;
        interface tx.outPort to rx.rxA;
    }
}
"""


def test_accepter_via_port_selects_the_receiving_port(tmp_path: Path) -> None:
    """A signal delivered on ``rxA`` fires only the ``via rxA`` accepter."""
    model = _load_inline_model(tmp_path, ACCEPT_VIA_MODEL)
    system = build_part_system(model, "PartAcceptVia::sys")
    if system.types_module is not None:
        system.types_module.install()
    coordinator = PartSystemCoordinator(system)

    coordinator.run(max_steps=20)

    configuration = coordinator.interpreters["rx"].configuration
    assert "right" in configuration
    assert "wrong" not in configuration


def test_fanout_to_parallel_receivers_accepts_once_per_receiver(
    tmp_path: Path,
) -> None:
    model = _load_inline_model(
        tmp_path,
        """package Fanout {
            item def Go;
            state def Sender {
                port output;
                entry; then ready; state ready;
                transition first ready do send new Go() via output then done;
            }
            state def Receiver parallel {
                port input;
                state left {
                    entry; then a; state a; state b;
                    transition first a accept Go via input then b;
                }
                state right {
                    entry; then a; state a; state b;
                    transition first a accept Go via input then b;
                }
            }
            part def Source { port output; exhibit state : Sender; }
            part def Sink { port input; exhibit state : Receiver; }
            part sys {
                part tx : Source; part rx1 : Sink; part rx2 : Sink;
                interface tx.output to rx1.input;
                interface tx.output to rx2.input;
            }
        }""",
    )
    coordinator = PartSystemCoordinator(build_part_system(model, "Fanout::sys"))
    coordinator.run()
    for receiver in ("rx1", "rx2"):
        states = coordinator.interpreters[receiver].configuration
        assert "left::b" in states
        assert "right::a" in states


TWICE_MODEL = """
package PartTwice {
    item def Go;

    state def B {
        port p;
        entry; then idle;
        state idle;
        transition first idle accept Go via p then done;
    }

    part def Rig {
        exhibit state a : B;
        exhibit state b : B;
    }

    part sys { part rig : Rig; }
}
"""


def test_multi_exhibit_part_rejects_the_same_state_def_twice(
    tmp_path: Path,
) -> None:
    model = _load_inline_model(tmp_path, TWICE_MODEL)
    with pytest.raises(UnsupportedConstructError, match="same state def"):
        build_part_system(model, "PartTwice::sys")


RIG_DELIVERY_MODEL = """
package RigDelivery {
    private import SI::*;
    item def Go;
    state def Sender {
        port outPort;
        entry; then idle;
        state idle;
        transition first idle accept after 0.1 [s]
            do send new Go() via outPort then done;
    }
    state def Receiver {
        port a;
        port b;
        entry; then one;
        state one;
        state second;
        state twice;
        transition first one accept Go via a then second;
        transition first second accept Go via b then twice;
    }
    part def Rig {
        exhibit state tx : Sender;
        exhibit state rx : Receiver;
    }
    part sys { part rig : Rig; }
}
"""


@pytest.mark.parametrize("portless", [False, True])
def test_rig_delivers_one_occurrence_per_receiving_exhibit(
    tmp_path: Path, portless: bool
) -> None:
    source = RIG_DELIVERY_MODEL
    if portless:
        source = source.replace("accept Go via a", "accept Go").replace(
            "accept Go via b", "accept Go"
        )
    system = build_part_system(
        _load_inline_model(tmp_path, source), "RigDelivery::sys"
    )
    coordinator = PartSystemCoordinator(system)

    trace, reason = coordinator.run()

    assert reason is StopReason.QUIESCENT
    assert coordinator.clock.time == 0.1
    assert "second" in coordinator.interpreters["rig.rx"].configuration
    assert "twice" not in coordinator.interpreters["rig.rx"].configuration
    deliveries = [
        entry
        for entry in trace
        if entry.instance == "rig.rx"
        and entry.step.event is not None
        and entry.step.event.name == "Go"
    ]
    assert len(deliveries) == 1


INSTANCE_COLLISION_MODEL = """
package Collision {
    private import SI::*;
    item def Go;
    state def A {
        port outPort;
        entry; then aliveA;
        state aliveA;
        transition first aliveA accept after 0.1 [s]
            do send new Go() via outPort then done;
    }
    state def B {
        entry; then aliveB;
        state aliveB;
        state received;
        transition first aliveB accept Go then received;
    }
    state def C { entry; then aliveC; state aliveC; }
    part def Rig { exhibit state a : A; exhibit state b : B; }
    part def Single { exhibit state : C; }
    part sys { part rig : Rig; part 'rig.a' : Single; }
}
"""


@pytest.mark.parametrize("single_first", [False, True])
def test_rig_instance_names_preserve_colliding_single_usages(
    tmp_path: Path, single_first: bool
) -> None:
    source = INSTANCE_COLLISION_MODEL
    if single_first:
        source = source.replace(
            "part rig : Rig; part 'rig.a' : Single;",
            "part 'rig.a' : Single; part rig : Rig;",
        )
    system = build_part_system(
        _load_inline_model(tmp_path, source), "Collision::sys"
    )
    assert len(system.instances) == len(system.statecharts) == 3
    names = {instance.behavior: instance.name for instance in system.instances}
    assert names["Collision::C"] == "rig.a"
    assert names["Collision::A"] != "rig.a"
    coordinator = PartSystemCoordinator(system)

    coordinator.run()

    assert coordinator.interpreters[names["Collision::A"]].final
    assert (
        "received"
        in coordinator.interpreters[names["Collision::B"]].configuration
    )
    assert "aliveC" in coordinator.interpreters["rig.a"].configuration

    output = tmp_path / "output"
    QuakeBackend().write(
        system, OutputOptions(output_dir=output, formats=("yaml",))
    )
    manifest = YAML(typ="safe").load(output / "sys.yaml")["quake_system"]
    assert len(manifest["instances"]) == 3
    assert manifest["routes"][0]["source"] == names["Collision::A"]
    assert manifest["routes"][0]["target"] == names["Collision::B"]
    charts = {
        item["name"]: item["statechart"] for item in manifest["instances"]
    }
    for behavior, name in names.items():
        content = str(charts[name])
        assert f"alive{behavior[-1]}" in content
