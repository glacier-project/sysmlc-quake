from pathlib import Path

import pytest
from sismic.io import export_to_yaml, import_from_yaml
from sysmlc.sysml.loading import load_model

from sysmlc_quake import Interpreter, build_statechart
from tests import _load_inline_model


@pytest.mark.parametrize("yaml", [False, True])
@pytest.mark.parametrize(
    ("watchdog", "target", "child_guard", "join_guard", "reverse", "expected"),
    [
        (1, "done", True, True, False, ["q::done", "joined"]),
        (1, "done", True, True, True, ["q::done", "joined"]),
        (2, "done", True, True, False, ["q::done", "joined"]),
        (0.5, "done", True, True, False, ["timed"]),
        (1, "done", False, True, False, ["timed"]),
        (1, "done", True, False, False, ["q::done", "timed"]),
        (1, "b", True, True, False, ["timed"]),
        (1, "escaped", True, True, False, ["timed"]),
    ],
)
def test_watchdog_deadline(
    tmp_path: Path,
    watchdog: float,
    target: str,
    child_guard: bool,
    join_guard: bool,
    reverse: bool,
    expected: list[str],
    yaml: bool,
) -> None:
    branches = [
        f"transition first q accept after {watchdog} [s] then timed;",
        f"transition first q if {str(join_guard).lower()} then joined;",
    ]
    if reverse:
        branches.reverse()
    model = _load_inline_model(
        tmp_path,
        f"""package Deadline {{
            private import SI::*;
            item def Reset;
            state def M {{
                entry; then q;
                state q {{
                    entry; then a;
                    state a; state b;
                    transition first a accept after 1 [s]
                        if {str(child_guard).lower()} then {target};
                    transition first b then done;
                }}
                state joined; state timed; state escaped;
                transition first q accept Reset then q;
                {" ".join(branches)}
            }}
        }}""",
    )
    chart = build_statechart(model, "Deadline::M")
    runtime = Interpreter(
        import_from_yaml(export_to_yaml(chart)) if yaml else chart
    )
    runtime.execute()
    # Rearm both timers. Old-generation deadlines must see no work.
    runtime.queue_at(0.25, 0, "Reset")
    runtime.clock.time = 0.25
    runtime.execute()
    targets = []
    for time in sorted({watchdog, 1, watchdog + 0.25, 1.25}):
        runtime.clock.time = time
        targets.extend(
            t.target for step in runtime.execute() for t in step.transitions
        )
        if time <= min(watchdog, 1):
            assert targets == []
    assert targets == expected


@pytest.mark.parametrize("yaml", [False, True])
def test_child_signal_due_at_watchdog(tmp_path: Path, yaml: bool) -> None:
    model = _load_inline_model(
        tmp_path,
        """package Deadline {
            private import SI::*;
            item def Finish; item def Escape;
            state def M {
                entry; then q;
                state q {
                    entry; then a;
                    state a;
                    transition first a accept Escape then escaped;
                    transition first a accept Finish then done;
                }
                state joined; state timed; state escaped;
                transition first q accept after 1 [s] then timed;
                transition first q then joined;
            }
        }""",
    )
    chart = build_statechart(model, "Deadline::M")
    if yaml:
        chart = import_from_yaml(export_to_yaml(chart))
    for events, microstep, expected in [
        (["Finish"], 0, "joined"),
        (["Finish"], 1, "timed"),
        (["Finish", "Escape"], 0, "timed"),
    ]:
        runtime = Interpreter(chart)
        runtime.execute()
        runtime.queue_at(1, microstep, *events)
        runtime.clock.time = 1
        runtime.execute()
        assert expected in runtime.configuration


DEADLINES = Path(__file__).parent / "fixtures/completion-deadline"


@pytest.mark.parametrize("yaml", [False, True])
@pytest.mark.parametrize(
    ("finish", "first_enabled", "winner"),
    [
        (True, True, "joined"),
        (False, True, "firstTimeout"),
        (False, False, "secondTimeout"),
    ],
)
def test_two_watchdogs(
    yaml: bool, finish: bool, first_enabled: bool, winner: str
) -> None:
    chart = build_statechart(load_model(DEADLINES), "Watch::Multi")
    runtime = Interpreter(
        import_from_yaml(export_to_yaml(chart)) if yaml else chart
    )
    runtime.execute()
    runtime.context["finish"] = finish
    runtime.context["firstEnabled"] = first_enabled
    runtime.clock.time = 0.001
    assert [
        t.target for step in runtime.execute() for t in step.transitions
    ] == ["q::done", winner]


@pytest.mark.parametrize("yaml", [False, True])
@pytest.mark.parametrize(
    ("machine", "joined"),
    [("Held", "outer::joined"), ("Peer", "p::left::joined")],
)
def test_watchdog_during_parent_hold(
    yaml: bool, machine: str, joined: str
) -> None:
    chart = build_statechart(load_model(DEADLINES), f"Watch::{machine}")
    runtime = Interpreter(
        import_from_yaml(export_to_yaml(chart)) if yaml else chart
    )
    runtime.execute()
    runtime.queue_at(0.001, 0, "Stop")
    runtime.clock.time = 0.001
    steps = runtime.execute()
    targets = [t.target for step in steps for t in step.transitions]
    assert joined in targets
    assert joined in runtime.configuration
    assert [s.event.name for s in steps if s.event][-1] == "Stop"
    if machine == "Peer":
        assert "p::right::work::ready" in runtime.configuration


def test_late_child_signal_stays_outside_retained_batch(tmp_path: Path) -> None:
    model = _load_inline_model(
        tmp_path,
        """package Late {
        private import SI::*;
        item def Stop; item def Finish;
        state def M {
            entry; then outer;
            state outer {
                entry; then q;
                state q {
                    entry; then a; state a;
                    transition first a accept Finish then done;
                }
                state timed; state joined;
                transition first q accept after 1 [s] then timed;
                transition first q then joined;
            }
            state stopped;
            transition first outer accept Stop if false then stopped;
        }
    }""",
    )
    runtime = Interpreter(build_statechart(model, "Late::M"))
    runtime.queue_at(1, 0, "Unused", "Stop")
    runtime.execute()
    runtime.clock.time = 1
    runtime.execute(max_steps=1)
    runtime.queue_at(1, 0, "Finish")
    steps = runtime.execute()
    assert [t.target for step in steps for t in step.transitions] == [
        "outer::timed"
    ]
    assert [s.event.name for s in steps if s.event][-2:] == ["Stop", "Finish"]
