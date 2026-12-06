from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sismic.model import BasicState, CompoundState
from sysmlc.errors import UnsupportedConstructError
from sysmlc.sysml.loading import load_model
from sysmlc.sysml.queries import state_definitions

from sysmlc_quake import build_statechart
from sysmlc_quake.runner import run_state_def
from sysmlc_quake.runtime import Interpreter
from tests.conftest import SM_EXAMPLES_BY_DIR, has_transition

if TYPE_CHECKING:
    from pathlib import Path

    import syside

EXAMPLE = SM_EXAMPLES_BY_DIR["sm08-nested-composite"]


@pytest.fixture(scope="module")
def model() -> syside.Model:
    return load_model(EXAMPLE.model_dir)


def test_composite_builds_scoped_hierarchy(
    model: syside.Model,
) -> None:
    """A substate owning substates becomes a CompoundState subtree.

    The composite carries relative-path children and its
    entry-selected initial, the within-composite transition connects
    relative-path endpoints.
    """
    sc = build_statechart(model, "SM08::MachineNested")
    assert isinstance(sc.state_for("running"), CompoundState)
    assert isinstance(sc.state_for("idle"), BasicState)
    assert sc.state_for("running").initial == "running::warming"
    assert "running::warming" in sc.states
    assert "running::hot" in sc.states
    assert sc.parent_for("running::warming") == "running"
    assert sc.parent_for("running::hot") == "running"
    assert sc.parent_for("idle") == "MachineNested"
    assert has_transition(sc, "running::warming", "running::hot")


def test_three_level_nesting_recurses(model: syside.Model) -> None:
    """Nesting recurses past one level."""
    sc = build_statechart(model, "SM08::MachineDeep")
    warming = sc.state_for("running::warming")
    assert isinstance(warming, CompoundState)
    assert warming.initial == "running::warming::low"
    assert "running::warming::low" in sc.states
    assert "running::warming::high" in sc.states


def test_name_collision_disambiguated_by_relative_path(
    model: syside.Model,
) -> None:
    """Substates sharing a name across composites do not collide."""
    sc = build_statechart(model, "SM08::MachineNameCollision")
    for name in (
        "groupA::active",
        "groupA::paused",
        "groupB::active",
        "groupB::paused",
    ):
        assert name in sc.states
    assert has_transition(sc, "groupA::active", "groupA::paused")
    assert has_transition(sc, "groupB::active", "groupB::paused")


def test_composite_out_without_done_never_completes(
    model: syside.Model,
) -> None:
    """An eventless transition out of a composite with no ``done`` waits.

    ``groupA`` has no ``then done`` anywhere inside it, so completion never
    fires on its entry (the rosetta rule): the machine stays in
    ``groupA::paused`` instead of reaching ``groupB``.
    """
    sc = build_statechart(model, "SM08::MachineNameCollision")
    interpreter = Interpreter(sc)
    interpreter.execute()
    assert "groupA::paused" in interpreter.configuration
    assert "groupB" not in interpreter.configuration


def test_deep_composite_out_without_done_never_completes(
    model: syside.Model,
) -> None:
    """``warming`` has no ``done``: its eventless exit never fires."""
    sc = build_statechart(model, "SM08::MachineDeep")
    interpreter = Interpreter(sc)
    interpreter.execute()
    assert "running::warming::high" in interpreter.configuration
    assert "running::cool" not in interpreter.configuration


def test_cross_boundary_out_resolves_dotted_source(
    model: syside.Model,
) -> None:
    """A transition out of a deep state resolves its dotted source."""
    sc = build_statechart(model, "SM08::MachineCrossOut")
    assert has_transition(sc, "running::hot", "stopped")


def test_cross_boundary_in_conflicts_with_initial_child(
    model: syside.Model,
) -> None:
    with pytest.raises(UnsupportedConstructError) as error:
        build_statechart(model, "SM08::MachineCrossIn")
    assert str(error.value) == (
        "transition 'idle' -> 'running::hot' enters a composite state "
        "from outside (deep entry): 'running' declares initial child "
        "'warming', but the target requires child 'hot'."
    )


def test_other_sm08_machines_initialize(model: syside.Model) -> None:
    for state in state_definitions(model):
        name = str(state.qualified_name)
        if name != "SM08::MachineCrossIn":
            assert not run_state_def(model, name, until=0).hit_step_cap, name


@pytest.mark.parametrize(
    ("outer_initial", "q_initial", "source"),
    [
        ("idle", "inner", "idle"),
        ("q", "waiting", "q.waiting"),
    ],
)
def test_nested_conflict_names_the_fresh_composite(
    tmp_path: Path, outer_initial: str, q_initial: str, source: str
) -> None:
    # The outer branch matches, or is already active. Only inner conflicts.
    (tmp_path / "model.sysml").write_text(f"""
        package P {{ state def M {{
            entry; then {outer_initial}; state idle;
            state q {{
                entry; then {q_initial}; state waiting;
                state inner {{ entry; then x; state x; state y; }}
            }}
            transition first {source} then q.inner.y;
        }} }}
    """)
    with pytest.raises(UnsupportedConstructError) as error:
        build_statechart(load_model(tmp_path), "P::M")
    assert "'q::inner' declares initial child 'x'" in error.value.message
    assert "requires child 'y'" in error.value.message


@pytest.mark.parametrize(
    ("initial", "child", "source", "target"),
    [
        ("idle", "entry; then c;", "idle", "q.c"),
        ("idle", "", "idle", "q.d"),
        ("q", "entry; then c;", "q.c", "q.d"),
    ],
)
def test_compatible_deep_entry_runs(
    tmp_path: Path,
    initial: str,
    child: str,
    source: str,
    target: str,
) -> None:
    (tmp_path / "model.sysml").write_text(f"""
        package P {{ private import ScalarValues::*;
            state def M {{
                attribute visits : Integer := 0;
                entry; then {initial}; state idle;
                state q {{
                    {child} state c; state d;
                    do assign visits := visits + 1;
                }}
                transition first {source} then {target};
            }}
        }}
    """)
    machine = Interpreter(build_statechart(load_model(tmp_path), "P::M"))
    machine.execute(max_steps=10)
    assert target.replace(".", "::") in machine.configuration
    assert machine.context["visits"] == 1


def test_cross_region_target_may_already_be_active(tmp_path: Path) -> None:
    (tmp_path / "model.sysml").write_text("""
        package P { state def M {
            entry; then p;
            state p parallel {
                state left { entry; then a; state a; }
                state right { entry; then c; state c; state d; }
            }
            transition first p.left.a then p.right.d;
        } }
    """)
    sc = build_statechart(load_model(tmp_path), "P::M")
    assert has_transition(sc, "p::left::a", "p::right::d")


def test_target_below_active_source_is_not_a_fresh_branch(
    tmp_path: Path,
) -> None:
    (tmp_path / "model.sysml").write_text("""
        package P { item def Go; state def M {
            entry; then q;
            state q { entry; then c; state c; state d; }
            transition first q accept Go then q.d;
        } }
    """)
    sc = build_statechart(load_model(tmp_path), "P::M")
    assert has_transition(sc, "q", "q::d")
