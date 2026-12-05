from io import StringIO
import logging
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from eppy.iddv940 import iddtxt
from eppy.modeleditor import IDF
import pytest

from main import EnergyPlusWorkflow
from eneragent.knowledge.service import EnergyPlusKnowledgeBase


@pytest.fixture
def model_factory(tmp_path, monkeypatch):
    class TestIDF(IDF):
        iddname = None

    idd = tmp_path / "Energy+.idd"
    idd.write_text(iddtxt, encoding="utf-8")
    TestIDF.setiddname(str(idd))
    for module in (
        "eneragent.knowledge.service",
        "eneragent.agent.optimization.modifier",
        "eneragent.agent.optimization.rules.physical",
    ):
        monkeypatch.setattr(f"{module}.IDF", TestIDF)

    def make(name, resistance=2.0, conductivity=1.0):
        model = TestIDF(StringIO("Version, 9.4;"))
        model.newidfobject(
            "LIGHTS", Name="123", Schedule_Name="789",
            Design_Level_Calculation_Method="LightingLevel", Lighting_Level=100,
        )
        model.newidfobject(
            "MATERIAL", Name="Lightweight", Roughness="Rough", Thickness=0.1,
            Conductivity=conductivity, Density=30, Specific_Heat=1400,
        )
        model.newidfobject("MATERIAL:NOMASS", Name="Insulation", Roughness="Rough", Thermal_Resistance=resistance)
        path = tmp_path / name
        model.saveas(str(path))
        return path

    return make, TestIDF, idd


def build_workflow(tmp_path, baseline, idd, num_workflows=1):
    logger = logging.getLogger("workflow-regressions")
    def initialize_simulation(workflow, idf_path, epw_path):
        workflow.idd_path = str(idd)

    with (
        patch.object(EnergyPlusWorkflow, "_setup_logging", return_value=logger),
        patch.object(EnergyPlusWorkflow, "_setup_workflow_logger", return_value=logger),
        patch.object(EnergyPlusWorkflow, "initialize_simulation_agent", new=initialize_simulation),
        patch.object(EnergyPlusWorkflow, "initialize_decision_agent", return_value=None),
    ):
        return EnergyPlusWorkflow(
            str(baseline), "test-key", num_workflows=num_workflows,
            log_dir=str(tmp_path / "logs"), optimization_dir=str(tmp_path / "optimized"),
            plot_dir=str(tmp_path / "plots"),
        )


def plan(object_type, **fields):
    return {"modifications": [{"object_type": object_type, "fields": fields}]}


def test_numeric_idd_fields_only_in_candidates_and_writes(tmp_path, model_factory):
    make, IDF, idd = model_factory
    source = make("baseline.idf")
    workflow = build_workflow(tmp_path, source, idd)
    workflow.knowledge_base = EnergyPlusKnowledgeBase(str(idd), str(source))
    context = workflow.knowledge_base.get_enhanced_context("照明")
    lights = next(row for row in context["matched_objects"] if row["object_type"] == "Lights")
    fields = {field["field_name"] for field in lights["candidate_fields"]}
    assert "Lighting_Level" in fields
    assert not fields.intersection({"Name", "Schedule_Name"})

    output = workflow.apply_optimization(
        plan("Lights", Name="existing_value * 0.5", Schedule_Name="existing_value * 0.5",
             Lighting_Level="existing_value * 0.8"),
        1,
    )
    changed = IDF(output).idfobjects["LIGHTS"][0]
    assert (changed.Name, changed.Schedule_Name, changed.Lighting_Level) == ("123", "789", 80)
    assert [row["field"] for row in workflow.round_parameter_updates] == ["Lighting_Level"]
    assert workflow.apply_optimization(plan("Lights", Lighting_Level="inf"), 2) is None


@pytest.mark.parametrize(
    ("current", "expression", "expected", "lock_expected"),
    [(2.0, "existing_value * 1.3", 2.4, False),
     (2.8, "existing_value * 1.3", 3.0, True),
     (2.0, "existing_value * 0.2", 1.0, False)],
)
def test_nomass_resistance_obeys_single_round_and_cumulative_bounds(
    tmp_path, model_factory, current, expression, expected, lock_expected
):
    make, IDF, idd = model_factory
    baseline = make("baseline.idf")
    source = make("current.idf", resistance=current)
    workflow = build_workflow(tmp_path, baseline, idd)
    workflow.current_idf_path = str(source)
    workflow.iteration_history = [{"idf_path": str(baseline)}]
    output = workflow.apply_optimization(plan("Material:NoMass", Thermal_Resistance=expression), 1)
    assert IDF(output).idfobjects["MATERIAL:NOMASS"][0].Thermal_Resistance == pytest.approx(expected)
    assert bool(workflow.round_boundary_locks) is lock_expected
    assert not workflow.field_locks


def test_conductivity_boundary_written_before_lock_without_touching_density(tmp_path, model_factory):
    make, IDF, idd = model_factory
    baseline = make("baseline.idf")
    source = make("current.idf", conductivity=0.65)
    workflow = build_workflow(tmp_path, baseline, idd)
    workflow.current_idf_path = str(source)
    workflow.iteration_history = [{"idf_path": str(baseline)}]
    output = workflow.apply_optimization(plan("Material", Conductivity="existing_value * 0.6"), 1)
    material = IDF(output).idfobjects["MATERIAL"][0]
    assert material.Conductivity == pytest.approx(0.60)
    assert material.Density == 30.0
    assert list(workflow.round_boundary_locks) == ["MATERIAL.LIGHTWEIGHT.CONDUCTIVITY"]
    assert not workflow.field_locks

    workflow.current_idf_path = output
    workflow.field_locks.update(workflow.round_boundary_locks)
    assert workflow.apply_optimization(plan("Material", Conductivity="existing_value * 0.9"), 2) is None


def test_parallel_models_locks_and_frequency_follow_accepted_rounds(tmp_path, monkeypatch):
    baseline_paths = {f"workflow_{i}": tmp_path / f"baseline_{i}.idf" for i in (1, 2)}
    candidates = {key: tmp_path / f"{key}_candidate.idf" for key in baseline_paths}
    for path in (*baseline_paths.values(), *candidates.values()):
        path.touch()
    workflow = build_workflow(tmp_path, baseline_paths["workflow_1"], "test.idd", num_workflows=2)
    for key, path in baseline_paths.items():
        workflow.workflows[key]["current_idf_path"] = str(path)
    barrier = Barrier(2, timeout=5)
    observed = {}

    def generate(worker, metrics, iteration):
        key = worker.current_workflow_id
        barrier.wait()
        observed[key] = (Path(worker.current_idf_path), metrics["total_site_energy_kwh"])
        return plan("Material", Conductivity=0.6, Density=80)

    def apply(worker, proposal, iteration):
        key = worker.current_workflow_id
        worker.round_parameter_detail_lines = ["Conductivity was updated"]
        worker.round_parameter_updates = [
            {"type": "Material", "name": name, "field": "Conductivity", "value": 0.6}
            for name in ("wall", "roof")
        ]
        worker.round_boundary_locks = {"MATERIAL.WALL.CONDUCTIVITY": "boundary"}
        return str(candidates[key])

    def simulate(worker, idf_path, iteration_name, workflow_id):
        assert Path(idf_path) in (baseline_paths[workflow_id], candidates[workflow_id])
        if iteration_name == "iteration_1" and workflow_id == "workflow_2":
            return None
        return workflow_id

    monkeypatch.setattr(EnergyPlusWorkflow, "generate_optimization_suggestions", generate)
    monkeypatch.setattr(EnergyPlusWorkflow, "apply_optimization", apply)
    monkeypatch.setattr(EnergyPlusWorkflow, "run_simulation", simulate)
    monkeypatch.setattr(
        EnergyPlusWorkflow, "extract_metrics",
        lambda self, key: {"total_site_energy_kwh": 100 if key == "workflow_1" else 200},
    )
    monkeypatch.setattr(EnergyPlusWorkflow, "_attach_workflow_thread_handler", lambda *args: None)
    monkeypatch.setattr(EnergyPlusWorkflow, "_detach_workflow_thread_handler", lambda *args: None)
    monkeypatch.setattr(EnergyPlusWorkflow, "_print_iteration_savings", lambda *args: None)
    monkeypatch.setattr(EnergyPlusWorkflow, "_print_parallel_final_report", lambda *args: None)
    workflow.run_optimization_loop(max_iterations=1)

    assert observed == {"workflow_1": (baseline_paths["workflow_1"], 100),
                        "workflow_2": (baseline_paths["workflow_2"], 200)}
    accepted, failed = (workflow.workflows[f"workflow_{i}"] for i in (1, 2))
    assert accepted["current_idf_path"] == str(candidates["workflow_1"])
    assert accepted["field_locks"] == {"MATERIAL.WALL.CONDUCTIVITY": "boundary"}
    assert accepted["suggestion_object_frequency"] == {"MATERIAL": 1}
    assert accepted["suggestion_field_frequency"] == {"MATERIAL.CONDUCTIVITY": 1}
    assert accepted["suggestion_field_frequency_by_iteration"] == {"1": {"MATERIAL.CONDUCTIVITY": 1}}
    assert len(accepted["iteration_history"][-1]["parameter_updates"]) == 2
    assert failed["current_idf_path"] == str(baseline_paths["workflow_2"])
    assert failed["field_locks"] == {}
    assert failed["field_modification_history"] == {}
    assert failed["suggestion_field_frequency"] == {}
    assert len(failed["iteration_history"]) == 1
