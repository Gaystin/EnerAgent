"""Streamlit Web module extracted from the original UI."""
from __future__ import annotations

import html
import os
import re
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from eneragent.config import WORKFLOW_PALETTE

__all__ = ['_build_metrics_dataframe', '_build_progressive_curve', '_build_total_energy_curve', '_build_all_workflows_progressive_curve', '_build_all_workflows_total_energy_curve', '_sanitize_export_name', '_prepare_matplotlib', '_export_workflow_curve_images', '_export_summary_curve_images', '_render_summary_curve_header', '_render_summary_total_energy_curve_header']


def _style_chart(chart: alt.Chart, height: int) -> alt.Chart:
    return (
        chart.properties(
            width=1080,
            height=height,
            padding={"left": 24, "right": 20, "top": 8, "bottom": 20},
        )
        .configure(background="#FCFCFA")
        .configure_view(strokeWidth=1, stroke="#C8D3DE", fill="#FFFFFF")
        .configure_axis(
            grid=True,
            gridColor="#D2DCE6",
            domainColor="#516575",
            tickColor="#516575",
            labelColor="#253946",
            titleColor="#1A2E3A",
            labelFont="sans-serif",
            titleFont="sans-serif",
        )
    )


def _build_metrics_dataframe(iteration_history: list[dict[str, Any]]) -> pd.DataFrame:
    if not iteration_history:
        return pd.DataFrame()

    rows = []
    baseline = iteration_history[0].get("metrics", {}) or {}
    base_total = float(baseline.get("total_site_energy_kwh", 0) or 0)
    base_eui = float(baseline.get("eui_kwh_per_m2", 0) or 0)
    base_cooling = float(baseline.get("total_cooling_kwh", 0) or 0)
    base_heating = float(baseline.get("total_heating_kwh", 0) or 0)

    def _pct(delta: float, base: float) -> float:
        if not base:
            return 0.0
        return (delta / base) * 100.0

    for item in iteration_history:
        metrics = item.get("metrics", {}) or {}
        total = float(metrics.get("total_site_energy_kwh", 0) or 0)
        eui = float(metrics.get("eui_kwh_per_m2", 0) or 0)
        cooling = float(metrics.get("total_cooling_kwh", 0) or 0)
        heating = float(metrics.get("total_heating_kwh", 0) or 0)

        total_delta = base_total - total
        eui_delta = base_eui - eui
        cooling_delta = base_cooling - cooling
        heating_delta = base_heating - heating

        rows.append(
            {
                "Iteration": int(item.get("iteration", 0) or 0),
                "Total Site Energy (kWh)": total,
                "EUI(kWh/m²)": eui,
                "Cooling Energy (kWh/m²)": cooling,
                "Heating Energy (kWh/m²)": heating,
                "Total Site Energy Savings (%)": _pct(total_delta, base_total),
                "EUI Savings (%)": _pct(eui_delta, base_eui),
                "Cooling Savings (%)": _pct(cooling_delta, base_cooling),
                "Heating Savings (%)": _pct(heating_delta, base_heating),
            }
        )
    return pd.DataFrame(rows)

def _build_progressive_curve(dataframe: pd.DataFrame, workflow_id: str):
    if dataframe.empty:
        return None

    melted = pd.DataFrame(
        {
            "Iteration": list(dataframe["Iteration"]) + list(dataframe["Iteration"]),
            "Value": list(dataframe["Cooling Energy (kWh/m²)"]) + list(dataframe["Heating Energy (kWh/m²)"]),
            "Metric": ["Cooling Energy"] * len(dataframe) + ["Heating Energy"] * len(dataframe),
        }
    )

    rounds = sorted({int(value) for value in dataframe["Iteration"].tolist()})
    chart = (
        alt.Chart(melted)
        .mark_line(point=alt.OverlayMarkDef(size=64, filled=True), strokeWidth=2.2)
        .encode(
            x=alt.X(
                "Iteration:O",
                title="Iteration",
                sort=rounds,
                axis=alt.Axis(labelAngle=0, labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, titleFontWeight="bold"),
            ),
            y=alt.Y(
                "Value:Q",
                title="Energy (kWh/m²)",
                axis=alt.Axis(labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, tickCount=6, titleFontWeight="bold"),
            ),
            color=alt.Color(
                "Metric:N",
                scale=alt.Scale(domain=["Cooling Energy", "Heating Energy"], range=["#1F77B4", "#E67E22"]),
                legend=None,
            ),
            strokeDash=alt.StrokeDash(
                "Metric:N",
                scale=alt.Scale(domain=["Cooling Energy", "Heating Energy"], range=[[1, 0], [8, 4]]),
            ),
            tooltip=["Iteration:O", "Metric:N", alt.Tooltip("Value:Q", format=".4f")],
        )
    )
    return _style_chart(chart, 350)

def _build_total_energy_curve(dataframe: pd.DataFrame, workflow_id: str):
    if dataframe.empty:
        return None

    rounds = sorted({int(value) for value in dataframe["Iteration"].tolist()})
    curve_df = pd.DataFrame(
        {
            "Iteration": list(dataframe["Iteration"]),
            "Total Site Energy (kWh)": list(dataframe["Total Site Energy (kWh)"]),
        }
    )
    chart = (
        alt.Chart(curve_df)
        .mark_line(point=alt.OverlayMarkDef(size=64, filled=True), strokeWidth=2.2, color="#2A9D8F")
        .encode(
            x=alt.X(
                "Iteration:O",
                title="Iteration",
                sort=rounds,
                axis=alt.Axis(labelAngle=0, labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, titleFontWeight="bold"),
            ),
            y=alt.Y(
                "Total Site Energy (kWh):Q",
                title="Total Site Energy (kWh)",
                axis=alt.Axis(labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, tickCount=6, titleFontWeight="bold"),
            ),
            tooltip=["Iteration:O", alt.Tooltip("Total Site Energy (kWh):Q", format=".4f")],
        )
    )
    return _style_chart(chart, 330)

@st.cache_data(show_spinner=False, max_entries=32)
def _build_all_workflows_progressive_curve(workflows: dict[str, dict[str, Any]]):
    rows = []
    for workflow_id, workflow_snapshot in sorted((workflows or {}).items()):
        dataframe = _build_metrics_dataframe(workflow_snapshot.get("iteration_history", []) or [])
        if dataframe.empty:
            continue
        for _, row in dataframe.iterrows():
            rows.append({"Workflow": workflow_id, "Iteration": int(row["Iteration"]), "Metric": "Cooling Energy", "Value": float(row["Cooling Energy (kWh/m²)"])})
            rows.append({"Workflow": workflow_id, "Iteration": int(row["Iteration"]), "Metric": "Heating Energy", "Value": float(row["Heating Energy (kWh/m²)"])})

    if not rows:
        return None

    curve_df = pd.DataFrame(rows)
    rounds = sorted({int(value) for value in curve_df["Iteration"].tolist()})
    workflow_ids = sorted({str(value) for value in curve_df["Workflow"].tolist()})
    color_range = [WORKFLOW_PALETTE[index % len(WORKFLOW_PALETTE)] for index in range(len(workflow_ids))]

    chart = (
        alt.Chart(curve_df)
        .mark_line(point=alt.OverlayMarkDef(size=56, filled=True), strokeWidth=2.0)
        .encode(
            x=alt.X(
                "Iteration:O",
                title="Iteration",
                sort=rounds,
                axis=alt.Axis(labelAngle=0, labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, titleFontWeight="bold"),
            ),
            y=alt.Y(
                "Value:Q",
                title="Energy (kWh/m²)",
                axis=alt.Axis(labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, tickCount=6, titleFontWeight="bold"),
            ),
            color=alt.Color(
                "Workflow:N",
                scale=alt.Scale(domain=workflow_ids, range=color_range),
                legend=None,
            ),
            strokeDash=alt.StrokeDash(
                "Metric:N",
                scale=alt.Scale(domain=["Cooling Energy", "Heating Energy"], range=[[1, 0], [8, 4]]),
                legend=None,
            ),
            tooltip=["Workflow:N", "Iteration:O", "Metric:N", alt.Tooltip("Value:Q", format=".4f")],
        )
    )
    return _style_chart(chart, 350)

@st.cache_data(show_spinner=False, max_entries=32)
def _build_all_workflows_total_energy_curve(workflows: dict[str, dict[str, Any]]):
    rows = []
    for workflow_id, workflow_snapshot in sorted((workflows or {}).items()):
        dataframe = _build_metrics_dataframe(workflow_snapshot.get("iteration_history", []) or [])
        if dataframe.empty:
            continue
        for _, row in dataframe.iterrows():
            rows.append(
                {
                    "Workflow": workflow_id,
                    "Iteration": int(row["Iteration"]),
                    "Total Site Energy (kWh)": float(row["Total Site Energy (kWh)"]),
                }
            )

    if not rows:
        return None

    curve_df = pd.DataFrame(rows)
    rounds = sorted({int(value) for value in curve_df["Iteration"].tolist()})
    workflow_ids = sorted({str(value) for value in curve_df["Workflow"].tolist()})
    color_range = [WORKFLOW_PALETTE[index % len(WORKFLOW_PALETTE)] for index in range(len(workflow_ids))]

    chart = (
        alt.Chart(curve_df)
        .mark_line(point=alt.OverlayMarkDef(size=56, filled=True), strokeWidth=2.0)
        .encode(
            x=alt.X(
                "Iteration:O",
                title="Iteration",
                sort=rounds,
                axis=alt.Axis(labelAngle=0, labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, titleFontWeight="bold"),
            ),
            y=alt.Y(
                "Total Site Energy (kWh):Q",
                title="Total Site Energy (kWh)",
                axis=alt.Axis(labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, tickCount=6, titleFontWeight="bold"),
            ),
            color=alt.Color(
                "Workflow:N",
                scale=alt.Scale(domain=workflow_ids, range=color_range),
                legend=None,
            ),
            tooltip=["Workflow:N", "Iteration:O", alt.Tooltip("Total Site Energy (kWh):Q", format=".4f")],
        )
    )
    return _style_chart(chart, 330)

def _sanitize_export_name(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(value or "")).strip("._")
    return cleaned or "chart"

def _prepare_matplotlib():
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    matplotlib.rcParams["axes.unicode_minus"] = False
    matplotlib.rcParams["font.family"] = "sans-serif"
    return matplotlib, plt

def _export_workflow_curve_images(plot_dir: str, workflow_id: str, dataframe: pd.DataFrame) -> None:
    if dataframe.empty:
        return
    if not plot_dir:
        return

    os.makedirs(plot_dir, exist_ok=True)
    _, plt = _prepare_matplotlib()

    safe_workflow_id = _sanitize_export_name(workflow_id)
    rounds = list(dataframe["Iteration"].astype(int))
    cooling = list(dataframe["Cooling Energy (kWh/m²)"].astype(float))
    heating = list(dataframe["Heating Energy (kWh/m²)"].astype(float))
    total_energy = list(dataframe["Total Site Energy (kWh)"].astype(float))

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.plot(rounds, cooling, color="#1F77B4", linestyle="-", marker="o", linewidth=2.4, label="Cooling")
    ax.plot(rounds, heating, color="#E67E22", linestyle="--", marker="s", linewidth=2.4, label="Heating")
    ax.set_title(f"{workflow_id} Cooling/Heating Curve")
    ax.set_xlabel("Iteration")
    ax.set_ylabel("Energy (kWh/m²)")
    ax.grid(True, alpha=0.3)
    if rounds:
        ax.set_xticks(list(range(min(rounds), max(rounds) + 1)))
    ax.legend()
    fig.savefig(os.path.join(plot_dir, f"{safe_workflow_id}_cooling_heating_curve.png"), bbox_inches="tight", dpi=150)
    fig.savefig(os.path.join(plot_dir, f"{safe_workflow_id}_cooling_heating_curve.svg"), bbox_inches="tight")
    plt.close(fig)

    fig_total, ax_total = plt.subplots(figsize=(10, 6))
    ax_total.plot(rounds, total_energy, color="#2A9D8F", linestyle="-", marker="o", linewidth=2.4, label="Total Site Energy")
    ax_total.set_title(f"{workflow_id} Total Site Energy Curve")
    ax_total.set_xlabel("Iteration")
    ax_total.set_ylabel("Energy (kWh)")
    ax_total.grid(True, alpha=0.3)
    if rounds:
        ax_total.set_xticks(list(range(min(rounds), max(rounds) + 1)))
    ax_total.legend()
    fig_total.savefig(os.path.join(plot_dir, f"{safe_workflow_id}_total_site_energy_curve.png"), bbox_inches="tight", dpi=150)
    fig_total.savefig(os.path.join(plot_dir, f"{safe_workflow_id}_total_site_energy_curve.svg"), bbox_inches="tight")
    plt.close(fig_total)

def _export_summary_curve_images(plot_dir: str, workflows: dict[str, dict[str, Any]]) -> None:
    if not workflows:
        return
    if not plot_dir:
        return

    os.makedirs(plot_dir, exist_ok=True)
    _, plt = _prepare_matplotlib()

    valid_workflows = []
    for workflow_id, workflow_snapshot in sorted(workflows.items()):
        dataframe = _build_metrics_dataframe(workflow_snapshot.get("iteration_history", []) or [])
        if dataframe.empty:
            continue
        valid_workflows.append((workflow_id, dataframe))

    if not valid_workflows:
        return

    fig, ax = plt.subplots(figsize=(12, 7))
    color_map = plt.get_cmap("tab10")
    for index, (workflow_id, dataframe) in enumerate(valid_workflows):
        color = color_map(index % 10)
        rounds = list(dataframe["Iteration"].astype(int))
        cooling = list(dataframe["Cooling Energy (kWh/m²)"].astype(float))
        heating = list(dataframe["Heating Energy (kWh/m²)"].astype(float))
        ax.plot(rounds, cooling, color=color, linestyle="-", marker="o", linewidth=2.2, label=f"{workflow_id} Cooling")
        ax.plot(rounds, heating, color=color, linestyle="--", marker="s", linewidth=2.2, label=f"{workflow_id} Heating")
    ax.set_title("Parallel Workflow Cooling/Heating Curves")
    ax.set_xlabel("Iteration")
    ax.set_ylabel("Energy (kWh/m²)")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8, ncol=2)
    fig.savefig(os.path.join(plot_dir, "summary_cooling_heating_curve.png"), bbox_inches="tight", dpi=150)
    fig.savefig(os.path.join(plot_dir, "summary_cooling_heating_curve.svg"), bbox_inches="tight")
    plt.close(fig)

    fig_total, ax_total = plt.subplots(figsize=(12, 7))
    for index, (workflow_id, dataframe) in enumerate(valid_workflows):
        color = color_map(index % 10)
        rounds = list(dataframe["Iteration"].astype(int))
        total_energy = list(dataframe["Total Site Energy (kWh)"].astype(float))
        ax_total.plot(rounds, total_energy, color=color, linestyle="-", marker="o", linewidth=2.2, label=workflow_id)
    ax_total.set_title("Parallel Workflow Total Site Energy Curves")
    ax_total.set_xlabel("Iteration")
    ax_total.set_ylabel("Energy (kWh)")
    ax_total.grid(True, alpha=0.3)
    ax_total.legend(fontsize=8, ncol=2)
    fig_total.savefig(os.path.join(plot_dir, "summary_total_site_energy_curve.png"), bbox_inches="tight", dpi=150)
    fig_total.savefig(os.path.join(plot_dir, "summary_total_site_energy_curve.svg"), bbox_inches="tight")
    plt.close(fig_total)

def _render_summary_curve_header(workflow_ids: list[str]) -> None:
    workflow_items = []
    for index, workflow_id in enumerate(workflow_ids):
        color = WORKFLOW_PALETTE[index % len(WORKFLOW_PALETTE)]
        workflow_items.append(
            f"<span class='chart-shell-legend-item'><span class='chart-shell-legend-swatch' style='background:{color}'></span>{html.escape(workflow_id)}</span>"
        )

    st.markdown(
        f"""
        <div class='chart-shell-header'>
            <div></div>
            <div class='chart-shell-title'>Parallel Workflow Cooling and Heating Curves</div>
            <div class='chart-shell-legend chart-shell-legend-stack'>
                <div class='chart-shell-legend-row'>
                    {''.join(workflow_items)}
                </div>
                <div class='chart-shell-legend-row'>
                    <span class='chart-shell-legend-item'><span class='chart-shell-legend-line chart-shell-legend-cooling'></span>Cooling Energy (solid)</span>
                    <span class='chart-shell-legend-item'><span class='chart-shell-legend-line chart-shell-legend-heating'></span>Heating Energy (dashed)</span>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

def _render_summary_total_energy_curve_header(workflow_ids: list[str]) -> None:
    workflow_items = []
    for index, workflow_id in enumerate(workflow_ids):
        color = WORKFLOW_PALETTE[index % len(WORKFLOW_PALETTE)]
        workflow_items.append(
            f"<span class='chart-shell-legend-item'><span class='chart-shell-legend-swatch' style='background:{color}'></span>{html.escape(workflow_id)}</span>"
        )

    st.markdown(
        f"""
        <div class='chart-shell-header'>
            <div></div>
            <div class='chart-shell-title'>Parallel Workflow Total Site Energy Curves</div>
            <div class='chart-shell-legend'>
                {''.join(workflow_items)}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
