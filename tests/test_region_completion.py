from __future__ import annotations

from pathlib import Path

import pytest
from sismic.io import export_to_yaml, import_from_yaml
from sysmlc.cli import main
from sysmlc.sysml.foreign_artifact.base import ForeignArtifact
from sysmlc.sysml.loading import load_model

from sysmlc_quake import build_statechart
from sysmlc_quake.runner import run_part_system
from sysmlc_quake.runtime import Interpreter
from tests import _load_inline_model

FIXTURE = Path(__file__).parent / "fixtures" / "region-completion"


@pytest.mark.parametrize("roundtrip", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize("root", [False, True], ids=["nested", "root"])
@pytest.mark.parametrize(
    ("extra", "swap", "names", "expected"),
    [
        (True, False, ("zFirst", "aSecond"), [2, 21]),
        (False, False, ("zFirst", "aSecond"), [12]),
        (False, True, ("zFirst", "aSecond"), [21]),
        (False, False, ("aFirst", "zSecond"), [12]),
    ],
)
def test_automatic_completion_checkpoints(
    tmp_path: Path,
    extra: bool,
    swap: bool,
    names: tuple[str, str],
    expected: list[int],
    root: bool,
    roundtrip: bool,
) -> None:
    regions = []
    for digit, name in enumerate(names, 1):
        path = "transition first w then done;"
        if extra and digit == 1:
            path = "state v; transition first w then v; transition first v then done;"
        regions.append(
            f"""state {name} {{
                exit assign sequence := sequence * 10 + {digit};
                entry; then w; state w; {path}
            }}"""
        )
    body = "".join(reversed(regions) if swap else regions)
    if not root:
        body = f"""entry; then p; state p parallel {{ {body} }}
            state joined; transition first p then joined;"""
    model = _load_inline_model(
        tmp_path,
        f"""package M {{ private import ScalarValues::*;
            state def Machine {"parallel" if root else ""} {{
                attribute sequence : Integer := 0;
                attribute result : Integer := 0;
                exit assign result := sequence;
                {body}
            }}
        }}""",
    )
    chart = build_statechart(model, "M::Machine")
    runtime = Interpreter(
        import_from_yaml(export_to_yaml(chart)) if roundtrip else chart
    )
    runtime.execute_once()
    for value in expected:
        runtime.execute_once()
        assert runtime.context["sequence"] == value
    runtime.execute()
    assert runtime.context["sequence"] == expected[-1]
    if root:
        assert runtime.final
        assert runtime.context["result"] == expected[-1]
    else:
        assert "joined" in runtime.configuration


def test_recursive_finalization_and_reentry() -> None:
    chart = build_statechart(load_model(FIXTURE), "RegionCompletion::Machine")
    runtime = Interpreter(chart)
    for start in [0.0, 0.004]:
        for offset, expected in [
            (0, 0),
            (0.001, 2),
            (0.002, 213),
            (0.003, 2134),
        ]:
            runtime.clock.time = start + offset
            runtime.execute()
            assert runtime.context["sequence"] == expected
        assert "idle" in runtime.configuration
    assert runtime.context["visits"] == 2


def test_parent_departure_exits_only_the_remaining_region(
    tmp_path: Path,
) -> None:
    model = _load_inline_model(
        tmp_path,
        """package Interrupt {
            private import ScalarValues::*;
            item def Stop;
            state def M {
                attribute sequence : Integer := 0;
                entry; then p;
                state p parallel {
                    state early {
                        exit assign sequence := sequence * 10 + 1;
                        entry; then w; state w; transition first w then done;
                    }
                    state waiting {
                        exit assign sequence := sequence * 10 + 2;
                        entry; then w; state w;
                    }
                }
                state stopped;
                transition first p accept Stop then stopped;
            }
        }""",
    )
    runtime = Interpreter(build_statechart(model, "Interrupt::M"))
    runtime.execute()
    assert runtime.context["sequence"] == 1
    assert "p::waiting::w" in runtime.configuration
    runtime.queue("Stop").execute()
    assert runtime.context["sequence"] == 12
    assert "stopped" in runtime.configuration


@pytest.mark.parametrize("roundtrip", [False, True], ids=["built", "yaml"])
@pytest.mark.parametrize("inputs", [("A", "B"), ("B", "A")])
def test_tied_sibling_inputs_finalize_in_declaration_order(
    tmp_path: Path, inputs: tuple[str, str], roundtrip: bool
) -> None:
    model = _load_inline_model(
        tmp_path,
        """package Tied {
            private import ScalarValues::*;
            item def A; item def B;
            state def M {
                attribute sequence : Integer := 0;
                entry; then p;
                state p parallel {
                    state zFirst {
                        exit assign sequence := sequence * 10 + 1;
                        entry; then w; state w;
                        transition first w accept A then done;
                    }
                    state aSecond {
                        exit assign sequence := sequence * 10 + 2;
                        entry; then w; state w;
                        transition first w accept B then done;
                    }
                }
                state joined;
                transition first p if sequence == 12 then joined;
            }
        }""",
    )
    chart = build_statechart(model, "Tied::M")
    runtime = Interpreter(
        import_from_yaml(export_to_yaml(chart)) if roundtrip else chart
    )
    runtime.execute()
    runtime.queue_at(1, 0, *inputs, "Unused")
    runtime.clock.time = 1
    runtime.execute()
    assert runtime.context["sequence"] == 12
    assert "joined" in runtime.configuration


@pytest.mark.parametrize(
    ("inputs", "advance", "guard", "marks", "stopped"),
    [
        (("B", "Observe", "A"), False, 32, [8, 10, 1, 12], False),
        (("B", "Observe", "Stop", "A"), False, 99, [8, 10, 1, 12, 42], False),
        (("B", "Observe", "Stop", "A"), False, 42, [8, 10, 1, 12, 42], True),
        (("B", "Observe", "A"), True, 32, [8, 2, 52, 10, 21], False),
        # firstRegion declares Escape, so the effect (2 + 50) finishes before
        # that region exits (52 * 10 + 1). The finished secondRegion exits
        # first.
        (("B", "Observe", "Escape"), False, 32, [8, 30, 2, 52, 521], True),
    ],
)
@pytest.mark.parametrize("roundtrip", [False, True], ids=["built", "yaml"])
def test_tied_input_guard_and_exit_effects(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    inputs: tuple[str, ...],
    advance: bool,
    guard: int,
    marks: list[int],
    stopped: bool,
    roundtrip: bool,
) -> None:
    model = _load_inline_model(
        tmp_path,
        f"""package Boundary {{
            private import ScalarValues::*;
            calc def record {{ in value : Integer; return : Integer; }}
            item def A; item def B; item def Observe; item def Stop; item def Escape;
            state def M {{
                attribute sequence : Integer := 0;
                attribute enabled : Boolean := false;
                entry; then p;
                state p parallel {{
                    state firstRegion {{
                        exit assign sequence := record(sequence * 10 + 1);
                        entry; then w; state w;
                        transition first w accept A if enabled and record(10) == 10 then done;
                        transition first w accept Escape if record(sequence + 30) == 30
                            do assign sequence := record(sequence + 50) then stopped;
                    }}
                    state secondRegion {{
                        exit assign sequence := record(sequence * 10 + 2);
                        entry; then w; state w;
                        transition first w accept B do assign enabled := true then done;
                    }}
                    state observer {{
                        entry; then wait; state wait; state deciding; state endState;
                        transition first wait accept Observe then deciding;
                        transition first deciding if record(8) == {8 if advance else 9}
                            do assign sequence := record(sequence + 50) - 50 then endState;
                    }}
                }}
                state stopped;
                transition first p accept Stop if record(sequence + 30) == {guard} then stopped;
            }}
        }}""",
    )
    support = tmp_path / "completion_marks_test.py"
    support.write_text(
        "def record(value: int) -> int:\n"
        "    print('MARK', value)\n"
        "    return value\n"
    )
    monkeypatch.syspath_prepend(tmp_path)
    chart = build_statechart(
        model, "Boundary::M", external=[ForeignArtifact(support, "python")]
    )
    runtime = Interpreter(
        import_from_yaml(export_to_yaml(chart)) if roundtrip else chart
    )
    runtime.execute()
    runtime.queue_at(1, 0, *inputs)
    runtime.clock.time = 1
    runtime.execute()
    assert [
        int(line.removeprefix("MARK "))
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("MARK ")
    ] == marks
    assert ("stopped" in runtime.configuration) == stopped


@pytest.mark.parametrize("recipient", ["sibling", "ancestor", "none"])
def test_cancelled_tied_timer_closes_the_checkpoint(
    tmp_path: Path, recipient: str
) -> None:
    model = _load_inline_model(
        tmp_path,
        """package Cancelled {
            private import ScalarValues::*; private import SI::*;
            item def B; item def Cancel; item def Observe; item def Stop; item def Notice;
            state def M {
                attribute sequence : Integer := 0;
                attribute seen : Integer := -1;
                port own;
                entry; then p;
                state p parallel {
                    state firstRegion {
                        exit action {
                            assign sequence := 1;
                            send new Notice() to own;
                        }
                        entry; then w; state w;
                        transition first w accept B then done;
                    }
                    state secondRegion {
                        entry; then w; state w; state y;
                        transition first w accept Cancel then y;
                        transition first w accept after 1 [s] then y;
                    }
                    state observer {
                        entry; then w; state w; state observed;
                        transition first w accept Observe
                            do assign seen := sequence then observed;
                    }
                    state listener {
                        entry; then w; state w; state notified;
                        transition first w accept Notice then notified;
                    }
                }
                state stopped;
                transition first p accept Stop if sequence == 1 then stopped;
            }
        }""",
    )
    runtime = Interpreter(build_statechart(model, "Cancelled::M"))
    # Both offers precede the equal-tag timer armed by initialization.
    # B completes the first region and Cancel retires the second's timer.
    runtime.queue_at(1, 0, "B", "Cancel")
    if recipient != "none":
        runtime.queue_at(1, 1, "Observe" if recipient == "sibling" else "Stop")
    runtime.execute()
    runtime.clock.time = 1
    runtime.execute()
    assert runtime.context["sequence"] == 1
    if recipient == "ancestor":
        assert "stopped" in runtime.configuration
    else:
        assert runtime.activation_tag("p::listener::notified") == (1, 3)
        assert runtime.context["seen"] == (1 if recipient == "sibling" else -1)


@pytest.mark.parametrize(
    ("inputs", "accept_value", "guard_reads", "stopped"),
    [
        (("B", "X", "Stop"), 1, [0, 1], True),
        (("B", "Stop", "X"), 1, [1], True),
        (("B", "X", "Stop", "Z"), 0, [0], True),
        (("B", "X", "Z", "Stop"), 0, [0, 1], False),
    ],
)
def test_shared_source_arbitration_with_a_pending_exit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    inputs: tuple[str, ...],
    accept_value: int,
    guard_reads: list[int],
    stopped: bool,
) -> None:
    model = _load_inline_model(
        tmp_path,
        """package SharedSource {
            private import ScalarValues::*;
            calc def observe { in value : Integer; return : Integer; }
            item def B; item def X; item def Stop; item def Z;
            state def M {
                attribute sequence : Integer := 0;
                entry; then p;
                state p parallel {
                    state firstRegion {
                        exit assign sequence := sequence * 10 + 1;
                        entry; then w; state w;
                        transition first w accept B then done;
                    }
                    state secondRegion {
                        exit assign sequence := sequence * 10 + 2;
                        entry; then w; state w; state busy;
                        transition first w accept Z then busy;
                        transition first w accept X then busy;
                        transition first w accept Stop if false then busy;
                    }
                }
                state stopped;
                transition first p accept Stop if observe(sequence) == ACCEPT_VALUE then stopped;
            }
        }""".replace("ACCEPT_VALUE", str(accept_value)),
    )
    support = tmp_path / "shared_source_probe.py"
    support.write_text(
        "def observe(value: int) -> int:\n"
        "    print('GUARD', value)\n"
        "    return value\n"
    )
    monkeypatch.syspath_prepend(tmp_path)
    chart = build_statechart(
        model, "SharedSource::M", external=[ForeignArtifact(support, "python")]
    )
    runtime = Interpreter(chart)
    runtime.execute()
    runtime.queue_at(1, 0, *inputs)
    runtime.clock.time = 1
    runtime.execute()
    assert [
        int(line.removeprefix("GUARD "))
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("GUARD ")
    ] == guard_reads
    assert ("stopped" in runtime.configuration) == stopped
    assert runtime.context["sequence"] == (12 if stopped else 1)


def test_coordinator_receives_finalized_region_sends() -> None:
    report = run_part_system(load_model(FIXTURE), "RegionCompletion::system")
    assert [
        event._sysmlc_payload.value
        for step in report.trace
        for event in step.step.sent_events
        if event.name == "Reading"
    ] == [213, 213]


def test_cli_runs_region_completion(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["quake", "run", str(FIXTURE), "-e", "RegionCompletion::Machine"])
        == 0
    )
    assert capsys.readouterr().out.count("Reading(value=213)") == 2
