from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sysmlc.errors import UnsupportedConstructError
from sysmlc.sysml.loading import load_model

from sysmlc_quake import build_statechart
from sysmlc_quake.runtime import Interpreter

if TYPE_CHECKING:
    from pathlib import Path


def test_calculated_local_reads_fresh_sibling_on_reentry(
    tmp_path: Path,
) -> None:
    (tmp_path / "model.sysml").write_text("""
        package Probe {
            private import ScalarValues::*;
            calc def twice { in x : Integer; return : Integer = 2*x; }
            state def Machine {
                attribute visits : Integer := 0;
                entry; then working;
                state working {
                    attribute sample : Integer := twice(counter);
                    attribute counter : Integer := 1;
                    entry action {
                        assign visits := visits + 1;
                        then assign counter := counter + 10;
                    }
                }
                state retry;
                transition first working if visits == 1 then retry;
                transition first retry then working;
            }
        }
    """)
    interpreter = Interpreter(
        build_statechart(load_model(tmp_path), "Probe::Machine")
    )
    interpreter.execute()
    assert interpreter.context["visits"] == 2
    assert interpreter.context["sample"] == 2
    assert interpreter.context["counter"] == 11


@pytest.mark.parametrize(
    ("declaration", "result", "diagnostic"),
    [
        (
            "attribute fixedValue : Integer = twice(n);",
            "fixedValue",
            "bound with",
        ),
        ("calc current : twice { in x := n; }", "current.y", "initial input"),
        ("calc current : twice { in x = n; }", "current", "occurrence"),
        ("", "factorial(n)", "recursive runtime calculation"),
    ],
)
def test_unavailable_runtime_semantics_are_diagnosed(
    tmp_path: Path, declaration: str, result: str, diagnostic: str
) -> None:
    (tmp_path / "model.sysml").write_text(f"""
    package Probe {{
        private import ScalarValues::*;
        calc def twice {{ in x : Integer; return y : Integer = 2*x; }}
        calc def factorial {{ in n : Integer; return : Integer = if n <= 1 ? 1 else n * factorial(n-1); }}
        state def Machine {{
            attribute n : Integer := 3;
            attribute observed : Integer := 0;
            {declaration}
            entry; then activeState;
            state activeState {{ entry assign observed := {result}; }}
        }}
    }}
    """)
    with pytest.raises(UnsupportedConstructError, match=diagnostic):
        build_statechart(load_model(tmp_path), "Probe::Machine")


@pytest.mark.parametrize("bound", ["1 + 0", "one"])
def test_calculation_accepts_bounds_evaluating_to_one(
    tmp_path: Path, bound: str
) -> None:
    (tmp_path / "model.sysml").write_text(f"""
        package Probe {{
            private import ScalarValues::*;
            attribute one : Integer = 1;
            calc def twice {{ in x : Integer[{bound}]; return y : Integer = 2*x; }}
            state def Machine {{
                attribute observed : Integer := 0;
                entry; then running;
                state running {{ entry assign observed := twice(3); }}
            }}
        }}
    """)
    interpreter = Interpreter(
        build_statechart(load_model(tmp_path), "Probe::Machine")
    )
    interpreter.execute()
    assert interpreter.context["observed"] == 6
