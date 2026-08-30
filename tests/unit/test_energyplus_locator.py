from pathlib import Path
from unittest.mock import Mock

from eneragent.agent.simulation import runner
from eneragent.agent.simulation.runner import SimulationRunner


def _create_energyplus_install(directory: Path, version: str = "24.2.0") -> Path:
    directory.mkdir(parents=True)
    executable = directory / "energyplus.exe"
    executable.touch()
    (directory / "Energy+.idd").write_text(f"!IDD_Version {version}\n", encoding="utf-8")
    return executable


def _build_runner() -> SimulationRunner:
    simulation_runner = SimulationRunner()
    simulation_runner.logger = Mock()
    return simulation_runner


def test_locates_renamed_energyplus_directory_anywhere_under_mounted_root(tmp_path, monkeypatch) -> None:
    expected = _create_energyplus_install(tmp_path / "任意目录" / "tools" / "renamed-install")
    monkeypatch.setattr(runner, "_cached_energyplus_exe", None)
    monkeypatch.setattr(runner, "_filesystem_roots", lambda: (str(tmp_path),))
    monkeypatch.setattr(runner.shutil, "which", lambda _name: None)

    assert _build_runner()._locate_energyplus() == str(expected)


def test_ignores_incompatible_energyplus_version(tmp_path, monkeypatch) -> None:
    _create_energyplus_install(tmp_path / "EnergyPlus-newer", version="25.1.0")
    monkeypatch.setattr(runner, "_cached_energyplus_exe", None)
    monkeypatch.setattr(runner, "_filesystem_roots", lambda: (str(tmp_path),))
    monkeypatch.setattr(runner.shutil, "which", lambda _name: None)

    assert _build_runner()._locate_energyplus() is None


def test_invalid_cached_path_is_replaced_by_current_installation(tmp_path, monkeypatch) -> None:
    missing_install = tmp_path / "removed" / "energyplus.exe"
    expected = _create_energyplus_install(tmp_path / "current" / "EnergyPlus")
    monkeypatch.setattr(runner, "_cached_energyplus_exe", str(missing_install))
    monkeypatch.setattr(runner, "_filesystem_roots", lambda: (str(tmp_path),))
    monkeypatch.setattr(runner.shutil, "which", lambda _name: None)

    assert _build_runner()._locate_energyplus() == str(expected)
