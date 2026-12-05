from pathlib import Path
from unittest.mock import Mock

from eneragent.agent.simulation import runner
from eneragent.agent.simulation.runner import SimulationRunner


def test_run_simulation_copies_auxiliary_files_into_temporary_directory(tmp_path, monkeypatch) -> None:
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    idf_path = input_dir / "in.idf"
    idf_path.write_text("Version,24.2;", encoding="utf-8")
    schedule_path = input_dir / "in.schedules.csv"
    schedule_path.write_text("value\n1\n", encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    simulation_runner = SimulationRunner()
    simulation_runner.logger = Mock()
    simulation_runner.eplus_exe = "energyplus.exe"
    simulation_runner.epw_path = "inputs/weather.epw"
    simulation_runner.optimization_dir = "results"
    simulation_runner.auxiliary_file_paths = [str(schedule_path)]
    simulation_runner._log_context = Mock()
    simulation_runner._record_workflow_timing = Mock()
    simulation_runner._ensure_sqlite_tabular_output = Mock()

    def fake_run(command, **kwargs):
        run_directory = Path(command[command.index("-d") + 1])
        assert run_directory.is_absolute()
        assert Path(kwargs["cwd"]) == run_directory
        assert Path(command[command.index("-w") + 1]) == input_dir / "weather.epw"
        assert Path(command[-1]).parent == run_directory
        assert (run_directory / "in.schedules.csv").read_text(encoding="utf-8") == "value\n1\n"
        return Mock(returncode=1, stderr=b"")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    assert simulation_runner.run_simulation(str(idf_path), "initial_baseline", workflow_id="workflow_1") is None
