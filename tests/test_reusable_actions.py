"""Execute the same finite behavior inline and through reference and typing."""

from pathlib import Path

import pytest
from sysmlc.errors import UnsupportedConstructError
from sysmlc.sysml.loading import load_model
from sysmlc.values import configure_model
from sysmlc_models.sm_examples import SM_EXAMPLES_DIR

from sysmlc_quake import build_statechart
from sysmlc_quake.coordinator import PartSystemCoordinator, StopReason
from sysmlc_quake.parts import build_part_system
from sysmlc_quake.runtime import Interpreter


@pytest.mark.parametrize("name", ["Machine", "Inline"])
def test_call_outputs_phase_and_instance_storage(name: str) -> None:
    qn = f"ReusableActions::{name}"
    interpreters = [
        Interpreter(
            build_statechart(
                configure_model(
                    load_model(SM_EXAMPLES_DIR / "reusable-actions"),
                    qn,
                    {"seed": seed},
                ),
                qn,
            )
        )
        for seed in (7, 3)
    ]
    for interpreter in interpreters:
        interpreter.execute()
    for interpreter, n, result in zip(
        interpreters, (15, 7), (1131, 1115), strict=True
    ):
        assert "passed" in interpreter.configuration
        assert not any(
            k.startswith("_sysmlc_call_") for k in interpreter.context
        )
        expected = {
            "n": n,
            "count": 5,
            "firstOutput": 11,
            "result": result,
            "phase": 234,
            "scratch": 90,
        }
        assert {k: interpreter.context[k] for k in expected} == expected


def test_referenced_send_reaches_connected_receiver() -> None:
    system = build_part_system(
        load_model(SM_EXAMPLES_DIR / "reusable-actions"),
        "ReusableActions::connected",
    )
    assert system.types_module is not None
    system.types_module.install()
    coordinator = PartSystemCoordinator(system)
    _, reason = coordinator.run(max_steps=50)
    assert reason is StopReason.QUIESCENT
    receiver = coordinator.interpreters["receiver"]
    assert "delivered" in receiver.configuration
    assert receiver.context["received"] == 42


@pytest.mark.parametrize("when", ["uninitialized", "before", "later phase"])
def test_unavailable_output_is_diagnosed(tmp_path: Path, when: str) -> None:
    assignment = "" if when == "uninitialized" else "assign y := 5;"
    statements = (
        "assign observed := work.y; then perform work;"
        if when == "before"
        else "perform work; then assign observed := work.y;"
    )
    guard = "observed == 5"
    if when == "later phase":
        statements = "perform work;"
        guard = "work.y == 5"
    (tmp_path / "model.sysml").write_text(f"""
        package OutputLifetime {{
            private import ScalarValues::*;
            action def Compute {{ out y : Integer; {assignment} }}
            state def Machine {{
                attribute observed : Integer := 0;
                action work : Compute;
                entry; then idle;
                state idle {{ entry action {{ {statements} }} }}
                state reached;
                transition first idle if {guard} then reached;
            }}
        }}
    """)
    model = load_model(tmp_path)
    with pytest.raises(
        UnsupportedConstructError, match=r"unavailable|before initialization"
    ):
        build_statechart(model, "OutputLifetime::Machine")


def test_enum_action_parameters_and_locals() -> None:
    model = load_model(SM_EXAMPLES_DIR / "reusable-actions")
    interpreter = Interpreter(build_statechart(model, "EnumActions::Machine"))
    interpreter.execute()
    assert "passed" in interpreter.configuration
