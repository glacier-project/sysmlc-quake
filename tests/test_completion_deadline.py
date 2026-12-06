from pathlib import Path

import pytest
from sismic.io import export_to_yaml, import_from_yaml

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
