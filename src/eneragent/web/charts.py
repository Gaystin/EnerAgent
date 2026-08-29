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
                "轮次": int(item.get("iteration", 0) or 0),
                "总建筑能耗(kWh)": total,
                "EUI(kWh/m²)": eui,
                "制冷能耗(kWh/m²)": cooling,
                "供暖能耗(kWh/m²)": heating,
                "总建筑能耗节能幅度(%)": _pct(total_delta, base_total),
                "EUI节能幅度(%)": _pct(eui_delta, base_eui),
                "制冷节能幅度(%)": _pct(cooling_delta, base_cooling),
                "供暖节能幅度(%)": _pct(heating_delta, base_heating),
            }
        )
    return pd.DataFrame(rows)

def _build_progressive_curve(dataframe: pd.DataFrame, workflow_id: str):
    if dataframe.empty:
        return None

    melted = pd.DataFrame(
        {
            "轮次": list(dataframe["轮次"]) + list(dataframe["轮次"]),
            "数值": list(dataframe["制冷能耗(kWh/m²)"]) + list(dataframe["供暖能耗(kWh/m²)"]),
            "指标": ["制冷能耗"] * len(dataframe) + ["供暖能耗"] * len(dataframe),
        }
    )

    rounds = sorted({int(value) for value in dataframe["轮次"].tolist()})
    return (
        alt.Chart(melted)
        .mark_line(point=alt.OverlayMarkDef(size=64, filled=True), strokeWidth=2.2)
        .encode(
            x=alt.X(
                "轮次:O",
                title="迭代轮次",
                sort=rounds,
                axis=alt.Axis(labelAngle=0, labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, titleFontWeight="bold"),
            ),
            y=alt.Y(
                "数值:Q",
                title="能耗 (kWh/m²)",
                axis=alt.Axis(labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, tickCount=6, titleFontWeight="bold"),
            ),
            color=alt.Color(
                "指标:N",
                scale=alt.Scale(domain=["制冷能耗", "供暖能耗"], range=["#1F77B4", "#E67E22"]),
                legend=None,
            ),
            strokeDash=alt.StrokeDash(
                "指标:N",
                scale=alt.Scale(domain=["制冷能耗", "供暖能耗"], range=[[1, 0], [8, 4]]),
            ),
            tooltip=["轮次:O", "指标:N", alt.Tooltip("数值:Q", format=".4f")],
        )
        .properties(
            width=1080,
            height=350,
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
            labelFont="Times New Roman",
            titleFont="Times New Roman",
        )
    )

def _build_total_energy_curve(dataframe: pd.DataFrame, workflow_id: str):
    if dataframe.empty:
        return None

    rounds = sorted({int(value) for value in dataframe["轮次"].tolist()})
    curve_df = pd.DataFrame(
        {
            "轮次": list(dataframe["轮次"]),
            "总建筑能耗(kWh)": list(dataframe["总建筑能耗(kWh)"]),
        }
    )
    return (
        alt.Chart(curve_df)
        .mark_line(point=alt.OverlayMarkDef(size=64, filled=True), strokeWidth=2.2, color="#2A9D8F")
        .encode(
            x=alt.X(
                "轮次:O",
                title="迭代轮次",
                sort=rounds,
                axis=alt.Axis(labelAngle=0, labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, titleFontWeight="bold"),
            ),
            y=alt.Y(
                "总建筑能耗(kWh):Q",
                title="总建筑能耗 (kWh)",
                axis=alt.Axis(labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, tickCount=6, titleFontWeight="bold"),
            ),
            tooltip=["轮次:O", alt.Tooltip("总建筑能耗(kWh):Q", format=".4f")],
        )
        .properties(
            width=1080,
            height=330,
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
            labelFont="Times New Roman",
            titleFont="Times New Roman",
        )
    )

@st.cache_data(show_spinner=False, max_entries=32)
def _build_all_workflows_progressive_curve(workflows: dict[str, dict[str, Any]]):
    rows = []
    for workflow_id, workflow_snapshot in sorted((workflows or {}).items()):
        dataframe = _build_metrics_dataframe(workflow_snapshot.get("iteration_history", []) or [])
        if dataframe.empty:
            continue
        for _, row in dataframe.iterrows():
            rows.append({"工作流": workflow_id, "轮次": int(row["轮次"]), "指标": "制冷能耗", "数值": float(row["制冷能耗(kWh/m²)"])})
            rows.append({"工作流": workflow_id, "轮次": int(row["轮次"]), "指标": "供暖能耗", "数值": float(row["供暖能耗(kWh/m²)"])})

    if not rows:
        return None

    curve_df = pd.DataFrame(rows)
    rounds = sorted({int(value) for value in curve_df["轮次"].tolist()})
    workflow_ids = sorted({str(value) for value in curve_df["工作流"].tolist()})
    color_range = [WORKFLOW_PALETTE[index % len(WORKFLOW_PALETTE)] for index in range(len(workflow_ids))]

    return (
        alt.Chart(curve_df)
        .mark_line(point=alt.OverlayMarkDef(size=56, filled=True), strokeWidth=2.0)
        .encode(
            x=alt.X(
                "轮次:O",
                title="迭代轮次",
                sort=rounds,
                axis=alt.Axis(labelAngle=0, labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, titleFontWeight="bold"),
            ),
            y=alt.Y(
                "数值:Q",
                title="能耗 (kWh/m²)",
                axis=alt.Axis(labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, tickCount=6, titleFontWeight="bold"),
            ),
            color=alt.Color(
                "工作流:N",
                scale=alt.Scale(domain=workflow_ids, range=color_range),
                legend=None,
            ),
            strokeDash=alt.StrokeDash(
                "指标:N",
                scale=alt.Scale(domain=["制冷能耗", "供暖能耗"], range=[[1, 0], [8, 4]]),
                legend=None,
            ),
            tooltip=["工作流:N", "轮次:O", "指标:N", alt.Tooltip("数值:Q", format=".4f")],
        )
        .properties(
            width=1080,
            height=350,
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
            labelFont="Times New Roman",
            titleFont="Times New Roman",
        )
    )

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
                    "工作流": workflow_id,
                    "轮次": int(row["轮次"]),
                    "总建筑能耗(kWh)": float(row["总建筑能耗(kWh)"]),
                }
            )

    if not rows:
        return None

    curve_df = pd.DataFrame(rows)
    rounds = sorted({int(value) for value in curve_df["轮次"].tolist()})
    workflow_ids = sorted({str(value) for value in curve_df["工作流"].tolist()})
    color_range = [WORKFLOW_PALETTE[index % len(WORKFLOW_PALETTE)] for index in range(len(workflow_ids))]

    return (
        alt.Chart(curve_df)
        .mark_line(point=alt.OverlayMarkDef(size=56, filled=True), strokeWidth=2.0)
        .encode(
            x=alt.X(
                "轮次:O",
                title="迭代轮次",
                sort=rounds,
                axis=alt.Axis(labelAngle=0, labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, titleFontWeight="bold"),
            ),
            y=alt.Y(
                "总建筑能耗(kWh):Q",
                title="总建筑能耗 (kWh)",
                axis=alt.Axis(labelFontSize=13, titleFontSize=15, labelPadding=6, titlePadding=10, tickCount=6, titleFontWeight="bold"),
            ),
            color=alt.Color(
                "工作流:N",
                scale=alt.Scale(domain=workflow_ids, range=color_range),
                legend=None,
            ),
            tooltip=["工作流:N", "轮次:O", alt.Tooltip("总建筑能耗(kWh):Q", format=".4f")],
        )
        .properties(
            width=1080,
            height=330,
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
            labelFont="Times New Roman",
            titleFont="Times New Roman",
        )
    )

def _sanitize_export_name(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(value or "")).strip("._")
    return cleaned or "chart"

def _prepare_matplotlib():
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    matplotlib.rcParams["axes.unicode_minus"] = False
    matplotlib.rcParams["font.family"] = "serif"
    matplotlib.rcParams["font.serif"] = ["Times New Roman"]
    return matplotlib, plt

def _export_workflow_curve_images(plot_dir: str, workflow_id: str, dataframe: pd.DataFrame) -> None:
    if dataframe.empty:
        return
    if not plot_dir:
        return

    os.makedirs(plot_dir, exist_ok=True)
    _, plt = _prepare_matplotlib()

    safe_workflow_id = _sanitize_export_name(workflow_id)
    rounds = list(dataframe["轮次"].astype(int))
    cooling = list(dataframe["制冷能耗(kWh/m²)"].astype(float))
    heating = list(dataframe["供暖能耗(kWh/m²)"].astype(float))
    total_energy = list(dataframe["总建筑能耗(kWh)"].astype(float))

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
        rounds = list(dataframe["轮次"].astype(int))
        cooling = list(dataframe["制冷能耗(kWh/m²)"].astype(float))
        heating = list(dataframe["供暖能耗(kWh/m²)"].astype(float))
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
        rounds = list(dataframe["轮次"].astype(int))
        total_energy = list(dataframe["总建筑能耗(kWh)"].astype(float))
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
            <div class='chart-shell-title'>并行工作流冷暖能耗迭代曲线</div>
            <div class='chart-shell-legend chart-shell-legend-stack'>
                <div class='chart-shell-legend-row'>
                    {''.join(workflow_items)}
                </div>
                <div class='chart-shell-legend-row'>
                    <span class='chart-shell-legend-item'><span class='chart-shell-legend-line chart-shell-legend-cooling'></span>制冷能耗（实线）</span>
                    <span class='chart-shell-legend-item'><span class='chart-shell-legend-line chart-shell-legend-heating'></span>供暖能耗（虚线）</span>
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
            <div class='chart-shell-title'>并行工作流总建筑能耗迭代曲线</div>
            <div class='chart-shell-legend'>
                {''.join(workflow_items)}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
