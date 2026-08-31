from datetime import datetime
import logging

from eneragent.web import runner
from eneragent.web.app import _build_web_run_id
from eneragent.web.snapshot import _build_empty_snapshot


def test_empty_snapshot_keeps_dashboard_contract() -> None:
    snapshot = _build_empty_snapshot({"num_workflows": 2}, status="starting")
    assert snapshot["status"] == "starting"
    assert snapshot["config"]["num_workflows"] == 2
    assert set(snapshot["workflows"]) == {"workflow_1", "workflow_2"}


def test_web_run_id_is_unique_within_the_same_minute() -> None:
    first = _build_web_run_id(datetime(2026, 8, 30, 16, 5, 1, 100))
    second = _build_web_run_id(datetime(2026, 8, 30, 16, 5, 1, 101))

    assert first == "20260830_160501_000100"
    assert second == "20260830_160501_000101"
    assert first != second


def test_web_runner_passes_target_to_workflow_constructor(monkeypatch, tmp_path) -> None:
    calls = {}

    class FakeWorkflow:
        def __init__(self, **kwargs):
            calls["config"] = kwargs
            self.logger = logging.getLogger("web-runner-target-test")
            self.workflows = {}

        def run_optimization_loop(self, max_iterations):
            calls["max_iterations"] = max_iterations

    class FakeThread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            pass

        def join(self, timeout=None):
            pass

    monkeypatch.setattr(runner, "EnergyPlusWorkflow", FakeWorkflow)
    monkeypatch.setattr(runner.threading, "Thread", FakeThread)
    monkeypatch.setattr(runner, "_write_snapshot", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner, "_attach_capture_handler", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner, "_compose_snapshot", lambda **kwargs: {})
    config = {
        "idf_path": "input.idf",
        "api_key": "test-api-key",
        "epw_path": "weather.epw",
        "log_dir": str(tmp_path / "logs"),
        "optimization_dir": str(tmp_path / "results"),
        "plot_dir": str(tmp_path / "plots"),
        "num_workflows": 2,
        "optimization_mode": "target",
        "early_stop_target_total_saving_pct": 30.0,
        "max_iterations": 8,
        "max_iterations_cap": 8,
    }

    runner._run_optimizer_in_thread(str(tmp_path / "snapshot.json"), config, {}, "test-api-key")

    assert calls["config"]["target_saving_pct"] == 30.0
    assert calls["config"]["auxiliary_file_paths"] == []
    assert calls["max_iterations"] == 8


def test_web_runner_marks_baseline_failure_as_error(monkeypatch, tmp_path) -> None:
    runtime_state = {}
    composed = {}

    class FakeWorkflow:
        def __init__(self, **kwargs):
            self.logger = logging.getLogger("web-runner-baseline-error-test")
            self.workflows = {"workflow_1": {"iteration_history": []}}

        def run_optimization_loop(self, max_iterations):
            pass

    class FakeThread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            pass

        def join(self, timeout=None):
            pass

    def capture_snapshot(**kwargs):
        composed.update(kwargs)
        return {}

    monkeypatch.setattr(runner, "EnergyPlusWorkflow", FakeWorkflow)
    monkeypatch.setattr(runner.threading, "Thread", FakeThread)
    monkeypatch.setattr(runner, "_write_snapshot", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner, "_attach_capture_handler", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner, "_compose_snapshot", capture_snapshot)
    config = {
        "idf_path": "input.idf",
        "epw_path": "weather.epw",
        "log_dir": str(tmp_path / "logs"),
        "optimization_dir": str(tmp_path / "results"),
        "plot_dir": str(tmp_path / "plots"),
        "num_workflows": 1,
        "max_iterations": 5,
    }

    runner._run_optimizer_in_thread(str(tmp_path / "snapshot.json"), config, runtime_state, "test-api-key")

    assert runtime_state["status"] == "error"
    assert "基准模拟失败" in runtime_state["error"]
    assert composed["status"] == "error"
    assert composed["error"] == runtime_state["error"]
