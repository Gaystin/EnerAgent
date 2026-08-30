from unittest.mock import Mock

from eneragent.reporting.plots import WorkflowPlots
from eneragent.web.charts import (
    _build_metrics_dataframe,
    _export_summary_curve_images,
    _export_workflow_curve_images,
)


def _iteration_history() -> list[dict]:
    return [
        {
            "iteration": 0,
            "metrics": {
                "total_cooling_kwh_per_m2": 30.0,
                "total_heating_kwh_per_m2": 20.0,
                "total_cooling_kwh": 3000.0,
                "total_heating_kwh": 2000.0,
                "total_site_energy_kwh": 5000.0,
                "eui_kwh_per_m2": 50.0,
            },
        },
        {
            "iteration": 1,
            "metrics": {
                "total_cooling_kwh_per_m2": 27.0,
                "total_heating_kwh_per_m2": 18.0,
                "total_cooling_kwh": 2700.0,
                "total_heating_kwh": 1800.0,
                "total_site_energy_kwh": 4500.0,
                "eui_kwh_per_m2": 45.0,
            },
        },
    ]


def test_parallel_plots_are_saved_as_matching_png_and_svg(tmp_path) -> None:
    plotter = WorkflowPlots()
    plotter.plot_dir = str(tmp_path)
    plotter.building_area_m2 = 100.0
    plotter.logger = Mock()
    workflows = {"workflow_1": {"iteration_history": _iteration_history()}}

    plotter._generate_parallel_energy_plots(workflows)

    png_names = {path.stem for path in tmp_path.glob("*.png")}
    svg_names = {path.stem for path in tmp_path.glob("*.svg")}
    assert len(png_names) == 6
    assert png_names == svg_names


def test_web_plots_are_saved_as_matching_png_and_svg(tmp_path) -> None:
    history = _iteration_history()
    dataframe = _build_metrics_dataframe(history)

    _export_workflow_curve_images(str(tmp_path), "workflow_1", dataframe)
    _export_summary_curve_images(str(tmp_path), {"workflow_1": {"iteration_history": history}})

    png_names = {path.stem for path in tmp_path.glob("*.png")}
    svg_names = {path.stem for path in tmp_path.glob("*.svg")}
    assert len(png_names) == 4
    assert png_names == svg_names
