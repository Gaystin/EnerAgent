from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import main


def test_main_runs_one_configured_workflow(monkeypatch) -> None:
    calls = {}
    run_dir = Path("Results") / "fixed-run"

    class FakeWorkflow:
        def __init__(self, **kwargs):
            calls["config"] = kwargs
            self.iteration_efficiency_agent = None

        def run_optimization_loop(self, max_iterations):
            calls["run_count"] = calls.get("run_count", 0) + 1
            calls["max_iterations"] = max_iterations

    weather_path = str(Path("weather") / "Wuhan.epw")
    monkeypatch.setattr(main, "EnergyPlusWorkflow", FakeWorkflow)
    monkeypatch.setattr(main, "WEATHER_PATH", weather_path)
    monkeypatch.setattr(main, "_build_run_directory", lambda started_at: run_dir)

    main.main()

    assert calls["run_count"] == 1
    assert calls["max_iterations"] == main.MAX_ITERATIONS
    assert calls["config"] == {
        "idf_path": main.IDF_PATH,
        "idd_path": main.IDD_PATH,
        "api_key_path": main.API_KEY_PATH,
        "epw_path": weather_path,
        "city_name": "Wuhan",
        "optimization_mode": "convergence",
        "log_dir": run_dir / main.LOG_DIR_NAME,
        "optimization_dir": run_dir / main.OPTIMIZATION_DIR_NAME,
        "plot_dir": run_dir / main.PLOT_DIR_NAME,
        "num_workflows": main.NUM_WORKFLOWS,
    }


def test_main_applies_target_saving_configuration(monkeypatch) -> None:
    calls = {}

    class FakeWorkflow:
        def __init__(self, **kwargs):
            calls["optimizer"] = self
            calls["config"] = kwargs
            self.iteration_efficiency_agent = SimpleNamespace(target_saving_pct=50.0)

        def run_optimization_loop(self, max_iterations):
            calls["max_iterations"] = max_iterations

    monkeypatch.setattr(main, "EnergyPlusWorkflow", FakeWorkflow)
    monkeypatch.setattr(main, "OPTIMIZATION_MODE", "target")
    monkeypatch.setattr(main, "TARGET_SAVING_PCT", 30.0)
    monkeypatch.setattr(main, "_build_run_directory", lambda started_at: Path("Results") / "fixed-target-run")

    main.main()

    optimizer = calls["optimizer"]
    assert calls["config"]["optimization_mode"] == "target"
    assert calls["max_iterations"] == main.MAX_ITERATIONS
    assert optimizer.max_iterations_cap == main.MAX_ITERATIONS
    assert optimizer.early_stop_target_total_saving_pct == 30.0
    assert optimizer.iteration_efficiency_agent.target_saving_pct == 30.0


def test_build_run_directory_for_convergence_mode(monkeypatch) -> None:
    monkeypatch.setattr(main, "WEATHER_PATH", str(Path("weather") / "Wuhan.epw"))
    monkeypatch.setattr(main, "OPTIMIZATION_MODE", "convergence")
    monkeypatch.setattr(main, "NUM_WORKFLOWS", 3)
    monkeypatch.setattr(main, "MAX_ITERATIONS", 20)

    run_dir = main._build_run_directory(datetime(2026, 8, 30, 15, 30, 45, 123456))

    assert run_dir == Path("Results") / "20260830_153045_123456-Wuhan-convergence-3-20"


def test_build_run_directory_for_target_mode(monkeypatch) -> None:
    monkeypatch.setattr(main, "WEATHER_PATH", str(Path("weather") / "Wuhan.epw"))
    monkeypatch.setattr(main, "OPTIMIZATION_MODE", "target")
    monkeypatch.setattr(main, "NUM_WORKFLOWS", 2)
    monkeypatch.setattr(main, "TARGET_SAVING_PCT", 35.5)

    run_dir = main._build_run_directory(datetime(2026, 8, 30, 15, 30, 45, 123456))

    assert run_dir == Path("Results") / "20260830_153045_123456-Wuhan-target-2-35.5"


def test_build_run_directory_rejects_unknown_mode(monkeypatch) -> None:
    monkeypatch.setattr(main, "OPTIMIZATION_MODE", "unknown")

    try:
        main._build_run_directory(datetime(2026, 8, 30))
    except ValueError as exc:
        assert str(exc) == "OPTIMIZATION_MODE must be 'convergence' or 'target'"
    else:
        raise AssertionError("Unknown optimization mode must be rejected")
