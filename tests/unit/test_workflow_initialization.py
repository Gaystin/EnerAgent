import logging
from pathlib import Path
from unittest.mock import patch

from main import EnergyPlusWorkflow
from eneragent.agent.decision.agent import DecisionAgent
from eneragent.agent.simulation.agent import SimulationAgent
from eneragent.logging.setup import LoggingSetup


def _build(
    mode: str,
    tmp_path: Path,
    target_saving_pct: float = 50.0,
    convergence_patience: int = 5,
    convergence_min_delta_pct: float = 0.2,
) -> EnergyPlusWorkflow:
    def initialize_simulation(workflow, idf_path, epw_path):
        workflow.idd_path = "Energy+.idd"

    with (
        patch.object(LoggingSetup, "_setup_logging", return_value=logging.getLogger(f"init-{mode}")),
        patch.object(LoggingSetup, "_setup_workflow_logger", return_value=logging.getLogger(f"workflow-{mode}")),
        patch.object(SimulationAgent, "initialize_simulation_agent", new=initialize_simulation),
        patch.object(DecisionAgent, "initialize_decision_agent", return_value=None),
    ):
        return EnergyPlusWorkflow(
            idf_path="input.idf",
            api_key="test-api-key",
            epw_path="weather.epw",
            log_dir=str(tmp_path / "logs"),
            optimization_dir=str(tmp_path / "results"),
            plot_dir=str(tmp_path / "plots"),
            num_workflows=2,
            optimization_mode=mode,
            target_saving_pct=target_saving_pct,
            convergence_patience=convergence_patience,
            convergence_min_delta_pct=convergence_min_delta_pct,
        )


def test_target_mode_initializes_all_original_state(tmp_path: Path) -> None:
    workflow = _build("target", tmp_path)
    assert set(workflow.workflows) == {"workflow_1", "workflow_2"}
    assert workflow.early_stop_target_enabled is True
    assert workflow.early_stop_convergence_enabled is False
    assert workflow.iteration_efficiency_agent is not None
    assert workflow.climate_adaptation_agent is not None
    assert workflow.field_keyword_rules
    assert workflow.field_locks == {}
    assert workflow.total_tokens_used == 0
    assert workflow.best_metrics_global is None


def test_target_saving_configuration_initializes_all_target_consumers(tmp_path: Path) -> None:
    workflow = _build("target", tmp_path, target_saving_pct=30.0)

    assert workflow.early_stop_target_total_saving_pct == 30.0
    assert workflow.iteration_efficiency_agent.target_saving_pct == 30.0


def test_convergence_mode_disables_target_context_agent(tmp_path: Path) -> None:
    workflow = _build(
        "convergence",
        tmp_path,
        convergence_patience=7,
        convergence_min_delta_pct=0.15,
    )
    assert workflow.early_stop_target_enabled is False
    assert workflow.early_stop_convergence_enabled is True
    assert workflow.iteration_efficiency_agent is None
    assert workflow.early_stop_convergence_patience == 7
    assert workflow.early_stop_min_delta_pct == 0.15
