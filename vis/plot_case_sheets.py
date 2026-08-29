from __future__ import annotations

import os
from pathlib import Path
import argparse
import numpy as np
import pandas as pd

os.environ.setdefault("MPLBACKEND", "Agg")

import matplotlib

matplotlib.use("Agg", force=True)
import matplotlib.pyplot as plt
from matplotlib import colors as mcolors


def _safe_mkdir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _set_plot_style() -> None:
    plt.style.use("seaborn-v0_8-whitegrid")
    plt.rcParams["figure.dpi"] = 140
    plt.rcParams["savefig.dpi"] = 220
    plt.rcParams["axes.labelsize"] = 20
    plt.rcParams["axes.titlesize"] = 20
    plt.rcParams["xtick.labelsize"] = 17
    plt.rcParams["ytick.labelsize"] = 17
    plt.rcParams["legend.fontsize"] = 13
    plt.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "Noto Sans CJK SC",
        "Arial Unicode MS",
    ]
    plt.rcParams["axes.unicode_minus"] = False


def _city_colors(names: list[str]) -> dict[str, tuple]:
    n = max(len(names), 2)
    start_rgb = np.array(mcolors.to_rgb("#4C78A8"))
    end_rgb = np.array(mcolors.to_rgb("#E97F89"))
    vals = np.linspace(0.0, 1.0, n)
    colors = {}
    for idx, name in enumerate(names):
        rgb = start_rgb * (1.0 - vals[idx]) + end_rgb * vals[idx]
        colors[name] = (*rgb.tolist(), 1.0)
    return colors


def _normalize_sheet_name(name: str) -> str:
    return str(name).strip()


def _wrap_two_word_label(label: str) -> str:
    parts = str(label).strip().split()
    if len(parts) == 2:
        return "\n".join(parts)
    if len(parts) == 3:
        return f"{parts[0]} {parts[1]}\n{parts[2]}"
    return str(label).strip()


def _plot_group(
    df: pd.DataFrame,
    types: list[str],
    title: str,
    out_path_prefix: Path,
    show: bool,
    left_ylim: float | None = None,
    spacing: float | None = None,
) -> None:
    if df.empty:
        return
    types_list = df["type"].tolist()
    colors = _city_colors(types_list)

    # Use a shared tighter spacing so wrapped labels can fit more tightly.
    if spacing is None:
        spacing = 1
    x = np.arange(len(types_list)) * spacing
    bar_w = 0.24

    fig_width = max(18.0, 2.55 * len(types_list))
    fig, ax = plt.subplots(figsize=(fig_width, 7.4))
    ax_right = ax.twinx()
    ax.set_axisbelow(True)
    ax_right.grid(False)

    for idx, row in df.iterrows():
        t = row["type"]
        color = colors[t]
        base = row["initial"]
        std = row["standard"]
        opt = row["optimized"]
        if not np.isnan(base):
            ax.bar(x[idx] - bar_w, base, width=bar_w, color=color, edgecolor="#333333", linewidth=1.0, alpha=0.55, hatch="///", zorder=3)
        if not np.isnan(std):
            ax.bar(x[idx], std, width=bar_w, color=color, edgecolor="#333333", linewidth=1.0, alpha=0.75, zorder=4)
        if not np.isnan(opt):
            ax.bar(x[idx] + bar_w, opt, width=bar_w, color=color, edgecolor="#333333", linewidth=1.0, alpha=0.92, zorder=5)

    saving = df["saving_ratio"].to_numpy(dtype=float)
    if saving.size and np.nanmax(saving) > 1.1:
        saving = saving / 100.0

    ax_right.plot(x, saving, color="#E3606D", marker="o", linewidth=2.2, markersize=6, zorder=6)

    ax.set_xlabel("Building type", fontsize=20)
    ax.set_ylabel("Energy intensity", fontsize=20)
    ax_right.set_ylabel("Saving ratio", fontsize=20, color="black")
    ax.set_xticks(x)
    wrapped_labels = [_wrap_two_word_label(label) for label in types_list]
    ax.set_xticklabels(wrapped_labels, rotation=0, ha="center", fontsize=17, color="black")
    ax.tick_params(axis="x", labelsize=17, colors="black")
    ax.tick_params(axis="y", labelsize=17, colors="black")
    ax_right.tick_params(axis="y", labelsize=17, colors="black")

    ax_right.set_ylim(0, 1)
    ax_right.set_yticks(np.arange(0, 1.01, 0.1))
    if left_ylim is not None:
        ax.set_ylim(0, float(left_ylim))
        try:
            ticks = np.linspace(0, float(left_ylim), num=11)
            ax.set_yticks(ticks)
        except Exception:
            pass

    ax.margins(x=0.04)
    ax.grid(axis="y", linestyle="--", linewidth=0.8, alpha=0.5)
    ax.grid(axis="x", visible=False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax_right.spines["top"].set_visible(False)

    from matplotlib.patches import Patch

    legend_handles = [
        Patch(facecolor="#BBBBBB", edgecolor="#333333", hatch="///", label="Baseline simulation"),
        Patch(facecolor="#BBBBBB", edgecolor="#333333", label="Standard"),
        Patch(facecolor="#BBBBBB", edgecolor="#333333", label="Optimized"),
    ]
    line_handle = plt.Line2D([0], [0], color="#E3606D", marker="o", linewidth=2.2, label="Saving ratio")
    legend = fig.legend(handles=legend_handles + [line_handle], loc="upper left", bbox_to_anchor=(0.06, 0.985), frameon=True, framealpha=0.95, edgecolor="black", fontsize=13)
    legend.set_zorder(30)
    legend.get_frame().set_facecolor("white")

    # no title per request
    fig.tight_layout(rect=[0, 0, 1, 1])
    png = out_path_prefix.with_suffix(".png")
    svg = out_path_prefix.with_suffix(".svg")
    fig.savefig(png, dpi=320)
    fig.savefig(svg)

    if show:
        plt.show()
    else:
        plt.close(fig)


def plot_sheet(df: pd.DataFrame, sheet_name: str, out_dir: Path, show: bool) -> None:
    # Expect columns: type, initial, standard, optimized, saving_ratio
    if df.shape[1] < 5:
        raise ValueError(f"Sheet '{sheet_name}' 数据列不足，至少需要5列")

    df = df.iloc[:, :5].copy()
    df.columns = ["type", "initial", "standard", "optimized", "saving_ratio"]
    df["type"] = df["type"].astype(str).str.strip()
    for col in ("initial", "standard", "optimized", "saving_ratio"):
        df[col] = pd.to_numeric(df[col].astype(str).str.replace(",", "", regex=False), errors="coerce")

    # Define primary group types
    primary = [
        "Large Office",
        "Medium Office",
        "Small Office",
        "Warehouse",
        "DOAS HVAC Building",
        "Standalone Retail",
        "Strip Mall",
        "Midrise Apartment",
        "Highrise Apartment",
        "Primary School",
    ]

    group1_df = df[df["type"].isin(primary)].copy()
    group2_df = df[~df["type"].isin(primary)].copy()

    # Keep original order as in sheet
    group1_df["type"] = pd.Categorical(group1_df["type"], categories=df["type"].tolist(), ordered=True)
    group1_df = group1_df.sort_values("type")
    group2_df["type"] = pd.Categorical(group2_df["type"], categories=df["type"].tolist(), ordered=True)
    group2_df = group2_df.sort_values("type")

    _safe_mkdir(out_dir)
    name = sheet_name
    key = sheet_name.lower()
    # Default left y limits per sheet and group (group1 = main, group2 = other)
    left1 = None
    left2 = None
    if "eui" in key:
        left1 = 300
        left2 = 2250
    elif "cool" in key:
        left1 = 60
        left2 = 50
    elif "heat" in key:
        left1 = 180
        left2 = 500

    if not group1_df.empty:
        _plot_group(group1_df.reset_index(drop=True), primary, "", out_dir / f"case_{name}_group_main", show, left_ylim=left1, spacing=1)
    if not group2_df.empty:
        _plot_group(group2_df.reset_index(drop=True), [], "", out_dir / f"case_{name}_group_other", show, left_ylim=left2, spacing=1)


def main() -> None:
    _set_plot_style()
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=str, default="case.xlsx", help="input Excel file (default: case.xlsx)")
    parser.add_argument("--out", type=str, default="figures/case", help="output directory (default: figures/case)")
    parser.add_argument("--show", action="store_true", help="show plots (for debugging)")
    args = parser.parse_args()

    wb = Path(args.input)
    out_dir = Path(args.out)
    if not wb.exists():
        raise FileNotFoundError(f"找不到文件: {wb}")

    xls = pd.ExcelFile(wb)
    # Use first three sheets
    sheet_names = xls.sheet_names[:3]
    for sheet in sheet_names:
        try:
            df = pd.read_excel(wb, sheet_name=sheet)
            name = _normalize_sheet_name(sheet).replace(" ", "_")
            plot_sheet(df, name, out_dir, args.show)
            print(f"Saved plots for sheet: {sheet} -> {out_dir}/case_{name}.png")
        except Exception as e:
            print(f"[WARN] Skip sheet {sheet} due to error: {e}")


if __name__ == "__main__":
    main()
