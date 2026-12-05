import pytest
from sysmlc.sysml.loading import load_model
from sysmlc_models.sm_examples import SM_EXAMPLES_DIR

from sysmlc_quake import build_statechart
from sysmlc_quake.runtime import Interpreter


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Machine", {"operand": 40, "observed": 6}),
        ("TwoCalls", {"firstResult": 6, "secondResult": 14}),
    ],
)
def test_calculation_results_survive_later_action_steps(
    name: str, expected: dict[str, int]
) -> None:
    model = load_model(SM_EXAMPLES_DIR / "reusable-actions")
    chart = build_statechart(model, f"OrderedCalculation::{name}")
    interpreter = Interpreter(chart)
    interpreter.execute()
    assert "passed" in interpreter.configuration
    assert {key: interpreter.context[key] for key in expected} == expected
