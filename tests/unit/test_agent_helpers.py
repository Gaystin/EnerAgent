import logging

from main import EnergyPlusWorkflow
from eneragent.agent.context.prompts import (
    build_novelty_directive,
    build_retry_anti_repeat_directive,
    get_field_usage_summary,
)
from eneragent.agent.context.history import LLMIterationEfficiencyAgent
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


def test_iteration_efficiency_directive_uses_configured_target() -> None:
    agent = LLMIterationEfficiencyAgent(target_saving_pct=30.0)
    history = [
        {"metrics": {"total_site_energy_kwh": 100.0}},
        {"metrics": {"total_site_energy_kwh": 72.0}},
    ]

    directive = agent.build_directive(history, {})

    assert "与目标30.00%的差距" in directive
    assert "跨越30%目标" in directive
    assert "尽快达到30%目标" in directive
    assert "50%目标" not in directive


def test_expression_behavior_is_preserved() -> None:
    workflow = object.__new__(EnergyPlusWorkflow)
    workflow.logger = logging.getLogger("expression-test")
    assert workflow._evaluate_expression("existing_value * 0.95", 100) == 95.0
    assert workflow._evaluate_expression("existing_value + 1", 23) == 24.0
    assert workflow._evaluate_expression("Autosize", "Autosize") == "Autosize"
