import json
from pathlib import Path

from eneragent.agent.climate import ClimateAdaptationAgent
from eneragent.agent.decision.plan_parser import parse_plan_json
from eneragent.agent.optimization.rules.hvac import is_hvac_object_type
from eneragent.agent.simulation.rules import SIMULATION_TIMEOUT_SECONDS


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_decision_parser_preserves_the_fixture_payload() -> None:
    content = (FIXTURES / "llm_plan.json").read_text(encoding="utf-8")
    assert parse_plan_json(content) == json.loads(content)


def test_climate_agent_reads_epw_and_builds_the_existing_directive() -> None:
    agent = ClimateAdaptationAgent()
    epw_path = str(FIXTURES / "minimal.epw")
    snapshot = agent._parse_epw(epw_path)
    directive = agent.build_directive(epw_path)

    assert snapshot.city_name == "TestCity"
    assert snapshot.annual_hdd18_c_day > 0
    assert snapshot.annual_cdd26_c_day > 0
    assert "【气候适应性上下文】" in directive
    assert "TestCity" in directive


def test_simulation_and_hvac_rules_retain_existing_values() -> None:
    assert SIMULATION_TIMEOUT_SECONDS == 600
    assert is_hvac_object_type("Coil:Heating:Water") is True
    assert is_hvac_object_type("Lights") is False
