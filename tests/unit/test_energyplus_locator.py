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


def test_prefers_versioned_install_directory_at_filesystem_root_over_path(tmp_path, monkeypatch) -> None:
    expected = _create_energyplus_install(tmp_path / "EnergyPlusV24-2-0")
    path_install = _create_energyplus_install(tmp_path / "path-install")
    monkeypatch.setattr(runner, "_filesystem_roots", lambda: (str(tmp_path),))
    monkeypatch.setattr(runner.shutil, "which", lambda _name: str(path_install))

    assert _build_runner()._locate_energyplus() == str(expected)


def test_ignores_incompatible_energyplus_version(tmp_path, monkeypatch) -> None:
    _create_energyplus_install(tmp_path / "EnergyPlusV24-2-0", version="25.1.0")
    monkeypatch.setattr(runner, "_filesystem_roots", lambda: (str(tmp_path),))
    monkeypatch.setattr(runner.shutil, "which", lambda _name: None)

    assert _build_runner()._locate_energyplus() is None


def test_uses_compatible_energyplus_from_path_when_root_installation_is_missing(tmp_path, monkeypatch) -> None:
    expected = _create_energyplus_install(tmp_path / "path-install")
    monkeypatch.setattr(runner, "_filesystem_roots", lambda: (str(tmp_path),))
    monkeypatch.setattr(runner.shutil, "which", lambda _name: str(expected))

    assert _build_runner()._locate_energyplus() == str(expected)


def test_ignores_energyplus_installation_nested_below_filesystem_root(tmp_path, monkeypatch) -> None:
    _create_energyplus_install(tmp_path / "nested" / "EnergyPlusV24-2-0")
    monkeypatch.setattr(runner, "_filesystem_roots", lambda: (str(tmp_path),))
    monkeypatch.setattr(runner.shutil, "which", lambda _name: None)

    assert _build_runner()._locate_energyplus() is None
