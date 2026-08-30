from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src" / "eneragent"

EXPECTED_FILES = {
    "agent/simulation": {"__init__.py", "agent.py", "runner.py", "metrics.py", "rules.py", "models.py"},
    "agent/decision": {
        "__init__.py", "agent.py", "plan_parser.py", "plan_validator.py",
        "plan_repair.py", "fallback.py", "models.py",
    },
    "agent/decision/prompts": {
        "__init__.py", "system.py", "user.py", "target_mode.py",
        "convergence_mode.py", "retry.py", "repair.py",
    },
    "agent/optimization": {
        "__init__.py", "agent.py", "modifier.py", "expressions.py",
        "field_validator.py", "models.py",
    },
    "agent/optimization/rules": {
        "__init__.py", "physical.py", "temperature.py", "hvac.py",
        "keyword.py", "method_fields.py", "conflicts.py",
    },
    "agent/climate": {
        "__init__.py", "agent.py", "epw_parser.py", "building_mode.py", "models.py", "prompts.py",
    },
    "agent/context": {
        "__init__.py", "agent.py", "history.py", "effectiveness.py", "frequency.py", "models.py", "prompts.py",
    },
    "workflow": {"__init__.py", "state.py", "parallel.py", "early_stop.py", "events.py"},
    "knowledge": {"__init__.py", "service.py", "idd_parser.py", "field_catalog.py", "value_rules.py", "models.py"},
    "libs/mappings": {
        "__init__.py", "object_keywords.py", "field_keywords.py",
        "field_semantics.py", "intent_rules.py", "registry.py",
    },
    "reporting": {"__init__.py", "plots.py", "summaries.py"},
    "logging": {"__init__.py", "setup.py", "workflow_handler.py"},
    "web": {"__init__.py", "app.py", "runner.py", "snapshot.py", "state.py", "charts.py", "styles.py", "views.py"},
}


def test_python_files_match_the_agreed_structure_contract() -> None:
    for relative_directory, expected in EXPECTED_FILES.items():
        directory = PACKAGE / relative_directory
        actual = {path.name for path in directory.glob("*.py")}
        assert actual == expected, f"{relative_directory}: expected={sorted(expected)}, actual={sorted(actual)}"


def test_every_contracted_module_contains_real_code() -> None:
    for relative_directory, names in EXPECTED_FILES.items():
        for name in names:
            source = (PACKAGE / relative_directory / name).read_text(encoding="utf-8").strip()
            assert source, f"Empty contracted module: {relative_directory}/{name}"


def test_removed_legacy_and_standalone_analysis_paths_stay_removed() -> None:
    assert not (ROOT / "main_v8.9.py").exists()
    assert not (ROOT / "web_visualization.py").exists()
    assert not (ROOT / "web_visualization copy.py").exists()
    assert not (ROOT / "analysis").exists()
    assert not (ROOT / "vis").exists()
    assert not (ROOT / "main_case.py").exists()
    assert not (ROOT / "main_task.py").exists()
    assert not (PACKAGE / "batch").exists()
    assert not (PACKAGE / "reporting" / "excel.py").exists()
    assert not (PACKAGE / "reporting" / "frequency.py").exists()
