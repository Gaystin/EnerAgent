import logging

from main import EnergyPlusWorkflow
from eneragent.agent.context.prompts import (
    build_novelty_directive,
    build_retry_anti_repeat_directive,
    get_field_usage_summary,
)
from eneragent.agent.decision.plan_parser import extract_plan_field_keys
from eneragent.agent.optimization.rules.temperature import get_temperature_mapping_issue


def test_context_helpers_keep_field_history() -> None:
    directive = build_novelty_directive({"LIGHTS.WATTS_PER_ZONE_FLOOR_AREA"}, {"LIGHTS.WATTS_PER_ZONE_FLOOR_AREA": 2})
    assert "LIGHTS.WATTS_PER_ZONE_FLOOR_AREA" in directive
    assert "2" not in build_retry_anti_repeat_directive(set(), set())
    assert "已使用 2 次" in get_field_usage_summary({"LIGHTS.WATTS_PER_ZONE_FLOOR_AREA": 2})


def test_decision_and_optimization_helpers() -> None:
    plan = {
        "reasoning": "降低照明功率",
        "modifications": [
            {"object_type": "Lights", "fields": {"Watts_per_Zone_Floor_Area": "existing_value * 0.9"}}
        ],
    }
    assert extract_plan_field_keys(plan) == {"LIGHTS.WATTS_PER_ZONE_FLOOR_AREA"}
    assert get_temperature_mapping_issue(plan, "降低照明功率") is None


def test_expression_behavior_is_preserved() -> None:
    workflow = object.__new__(EnergyPlusWorkflow)
    workflow.logger = logging.getLogger("expression-test")
    assert workflow._evaluate_expression("existing_value * 0.95", 100) == 95.0
    assert workflow._evaluate_expression("existing_value + 1", 23) == 24.0
    assert workflow._evaluate_expression("Autosize", "Autosize") == "Autosize"
