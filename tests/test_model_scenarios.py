from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sysmlc_models.scenarios import SCENARIOS
from sysmlc_models.sm_examples import SM_EXAMPLES, SmExample
from sysmlc_models.validation import (
    Entry,
    Scenario,
    validate_quake_initialization,
    validate_scenario,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    "scenario",
    [s for s in SCENARIOS if "quake" in s.backends],
    ids=lambda s: s.name,
)
def test_shared_model_scenario(scenario: Scenario, tmp_path: Path) -> None:
    validate_scenario(scenario, "quake", tmp_path)


@pytest.mark.parametrize(
    "example",
    # SM08 mixes accepted machines with a deep-entry rejection; its
    # per-machine initialization checks live in test_sm08_nested_composite.
    [e for e in SM_EXAMPLES if e.dir_name != "sm08-nested-composite"],
    ids=lambda e: e.dir_name,
)
def test_shared_corpus_initialization(example: SmExample) -> None:
    validate_quake_initialization(f"sm-examples/{example.dir_name}")


def test_nested_entry_with_no_declared_initial(tmp_path: Path) -> None:
    model = tmp_path / "model"
    model.mkdir()
    (model / "machine.sysml").write_text(
        """
        package Nested {
            private import ScalarValues::*;
            state def Machine {
                attribute sequence : Integer := 0;
                entry; then outside;
                state outside;
                state group {
                    entry assign sequence := sequence * 10 + 1;
                    state zulu { entry assign sequence := sequence * 10 + 9; }
                    state alpha { entry assign sequence := sequence * 10 + 2; }
                }
                state detour;
                transition first outside then group.alpha;
                transition first group.alpha then detour;
                transition first detour then group;
            }
        }
        """
    )
    scenario = Scenario(
        name="nested-entry",
        model=str(model),
        element="Nested::Machine",
        horizon_ms=10,
        entries=tuple(
            Entry(0, state)
            for state in ("outside", "group::alpha", "detour", "group::zulu")
        ),
        attributes=(("sequence", 1219),),
    )
    validate_scenario(scenario, "quake", tmp_path / "build")
