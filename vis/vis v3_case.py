import argparse
import os
import re
import textwrap
from pathlib import Path
from typing import Dict, List, Tuple

# Avoid matplotlib tkinter crashes in multi-threaded/batch environments on Windows.
os.environ.setdefault("MPLBACKEND", "Agg")

import matplotlib
matplotlib.use("Agg", force=True)
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
from matplotlib import colors as mcolors
import numpy as np
import pandas as pd

try:
    import seaborn as sns
except ImportError as exc:
    raise RuntimeError(
        "Missing dependency: seaborn. Please install it in your environment first (pip install seaborn)."
    ) from exc


REQUIRED_SHEETS = {
    "run_summary",
    "object_frequency",
    "field_frequency",
}

# Building name mapping: long folder names -> short display names
BUILDING_NAME_MAP = {
    "2ZoneDataCenterHVAC_wEconomizer_FullYear": "Data Center",
    "RefBldgFullServiceRestaurantNew2004_Chicago": "Full Service Restaurant",
    "RefBldgHospitalNew2004_Chicago": "Hospital",
    "RefBldgLargeHotelNew2004_Chicago": "Large Hotel",
    "RefBldgLargeOfficeNew2004_Chicago": "Large Office",
    "RefBldgMediumOfficeNew2004_Chicago": "Medium Office",
    "RefBldgMidriseApartmentNew2004_Chicago": "Midrise Apartment",
    "RefBldgOutPatientNew2004_Chicago": "Outpatient Healthcare",
    "RefBldgPrimarySchoolNew2004_Chicago": "Primary School",
    "RefBldgQuickServiceRestaurantNew2004_Chicago": "Quick Service Restaurant",
    "RefBldgSecondarySchoolNew2004_Chicago": "Secondary School",
    "RefBldgSmallHotelNew2004_Chicago": "Small Hotel",
    "RefBldgSmallOfficeNew2004_Chicago": "Small Office",
    "RefBldgStand-aloneRetailNew2004_Chicago": "Standalone Retail",
    "RefBldgStripMallNew2004_Chicago": "Strip Mall",
    "RefBldgSuperMarketNew2004_Chicago": "Supermarket",
    "RefBldgWarehouseNew2004_Chicago": "Warehouse",
    "SmallOffice_CentralDOAS": "DOAS",
}


def _safe_mkdir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _save_figure(fig: plt.Figure, out_file: Path) -> None:
    # Use bbox_inches instead of tight_layout to avoid layout warnings on dense labels.
    base = out_file.with_suffix("") if out_file.suffix else out_file
    fig.savefig(base.with_suffix(".png"), bbox_inches="tight", pad_inches=0.2)
    fig.savefig(base.with_suffix(".svg"), bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)


def _wrap_label(label: str, width: int = 18) -> str:
    text = str(label)
    if len(text) <= width:
        return text
    return "\n".join(textwrap.wrap(text, width=width, break_long_words=False, break_on_hyphens=False))


def _wrap_building_label(label: str) -> str:
    text = str(label).strip()
    if not text:
        return text
    return "\n".join(part for part in text.split() if part)


def _percent_annot_df(pivot: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        np.vectorize(lambda value: f"{float(value):.1f}%")(pivot.to_numpy(dtype=float)),
        index=pivot.index,
        columns=pivot.columns,
    )


def _split_pivot_rows(pivot: pd.DataFrame, parts: int) -> List[pd.DataFrame]:
    if parts <= 1 or pivot.empty:
        return [pivot]

    row_count = len(pivot.index)
    if row_count <= parts:
        return [pivot.iloc[[idx]].copy() for idx in range(row_count)]

    chunk_size = int(np.ceil(row_count / float(parts)))
    chunks: List[pd.DataFrame] = []
    for start in range(0, row_count, chunk_size):
        chunks.append(pivot.iloc[start:start + chunk_size].copy())
    return chunks


def _blue_red_cmap() -> mcolors.Colormap:
    # High values -> red, low values -> blue.
    # Use warm red and softened blue with a gentle neutral transition.
    color_list = [
        "#5B84B1",  # low: soft blue
        "#D9E6F2",  # light blue
        "#F4E6DE",  # warm neutral
        "#E47C6B",  # warm red
    ]
    return mcolors.LinearSegmentedColormap.from_list("warm_blue_to_red", color_list, N=256)


def _red_blue_palette(n: int) -> List:
    # For bar charts: top bars red -> bottom bars blue (soft, not too dark).
    base = _blue_red_cmap()
    # Descending on this cmap gives red->blue for top-to-bottom bars.
    trim = base(np.linspace(0.95, 0.05, max(n, 2)))
    if n <= 1:
        return [trim[0]]
    return [trim[i] for i in range(n)]


def _building_order_key(building: str) -> Tuple[int, str]:
    # Sort buildings lexicographically by default
    return 0, str(building).lower()


def _building_colors(buildings: List[str]) -> Dict[str, tuple]:
    # Match vis v2 color logic: linear gradient from blue to red on ordered buildings.
    ordered = sorted(set(buildings), key=_building_order_key)
    n = max(len(ordered), 2)
    start_rgb = np.array(mcolors.to_rgb("#4C78A8"))
    end_rgb = np.array(mcolors.to_rgb("#E97F89"))
    vals = np.linspace(0.0, 1.0, n)
    color_map: Dict[str, tuple] = {}
    for idx, building in enumerate(ordered):
        rgb = start_rgb * (1.0 - vals[idx]) + end_rgb * vals[idx]
        color_map[building] = (*rgb.tolist(), 1.0)
    return color_map


def _normalize_status(df: pd.DataFrame) -> pd.DataFrame:
    if "run_status" not in df.columns:
        return df.copy()
    out = df.copy()
    out["run_status"] = out["run_status"].astype(str).str.lower().str.strip()
    return out


def _filter_success(df: pd.DataFrame) -> pd.DataFrame:
    if "run_status" not in df.columns:
        return df.copy()
    mask = df["run_status"].isna() | (df["run_status"] == "success")
    return df.loc[mask].copy()


def _normalize_frequency_by_iterations(freq_df: pd.DataFrame, run_df: pd.DataFrame) -> pd.DataFrame:
    # Normalize each workflow-level frequency by its executed iteration count.
    out = freq_df.copy()
    if "frequency" not in out.columns or "run_key" not in out.columns:
        return out

    # Prefer iterations_effective when available.
    if "iterations_effective" in run_df.columns:
        run_meta = run_df[["run_key", "iterations_effective"]].drop_duplicates().copy()
        run_meta["iterations_effective"] = pd.to_numeric(run_meta["iterations_effective"], errors="coerce")
    else:
        run_meta = run_df[["run_key", "iterations_executed"]].drop_duplicates().copy()
        run_meta["iterations_effective"] = pd.to_numeric(run_meta["iterations_executed"], errors="coerce") - 1

    out = out.merge(run_meta[["run_key", "iterations_effective"]], on="run_key", how="left")
    out["raw_frequency"] = pd.to_numeric(out["frequency"], errors="coerce")

    valid_den = out["iterations_effective"] > 0
    out["frequency_ratio"] = np.where(valid_den, out["raw_frequency"] / out["iterations_effective"], np.nan)
    out["frequency_pct"] = out["frequency_ratio"] * 100.0

    out["frequency"] = out["frequency_pct"]
    return out


def _extract_run_order(run_tag: str) -> float:
    if pd.isna(run_tag):
        return np.nan
    text = str(run_tag)
    match = re.search(r"(\d+)", text)
    if not match:
        return np.nan
    return float(match.group(1))


def discover_building_excels(root_dir: Path) -> List[Path]:
    """Discover xlsx files from Case-result structure: each building folder contains one xlsx."""
    files = []
    for folder in sorted([p for p in root_dir.iterdir() if p.is_dir()], key=lambda p: p.name.lower()):
        folder_files = sorted(folder.glob("*.xlsx"), key=lambda p: p.name.lower())
        folder_files = [p for p in folder_files if not p.name.startswith("~$")]
        files.extend(folder_files)
    return files


def load_building_workbook(path: Path, building_name: str) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    xls = pd.ExcelFile(path)
    sheet_names = set(xls.sheet_names)
    missing = REQUIRED_SHEETS - sheet_names
    if missing:
        raise ValueError(f"Workbook missing required sheets: {sorted(missing)} | file={path}")

    run_summary = pd.read_excel(path, sheet_name="run_summary")
    object_freq = pd.read_excel(path, sheet_name="object_frequency")
    field_freq = pd.read_excel(path, sheet_name="field_frequency")

    # Add building name as primary identifier (instead of city)
    for df in (run_summary, object_freq, field_freq):
        df["building_name"] = building_name
        df["source_file"] = str(path)

    return run_summary, object_freq, field_freq


def load_all_data(root_dir: Path) -> Dict[str, pd.DataFrame]:
    excel_files = discover_building_excels(root_dir)
    if not excel_files:
        raise FileNotFoundError(f"No Excel files found under: {root_dir}")

    run_list: List[pd.DataFrame] = []
    obj_list: List[pd.DataFrame] = []
    fld_list: List[pd.DataFrame] = []

    for file_path in excel_files:
        building_name = file_path.parent.name
        try:
            run_df, obj_df, fld_df = load_building_workbook(file_path, building_name)
            run_list.append(run_df)
            obj_list.append(obj_df)
            fld_list.append(fld_df)
            print(f"[OK] Loaded: {building_name} from {file_path}")
        except Exception as exc:
            print(f"[WARN] Skip file due to error: {file_path} | {exc}")

    if not run_list:
        raise RuntimeError("No valid workbook loaded. Please check Excel structure.")

    run_all = pd.concat(run_list, ignore_index=True)
    obj_all = pd.concat(obj_list, ignore_index=True)
    fld_all = pd.concat(fld_list, ignore_index=True)

    run_all = _normalize_status(run_all)
    obj_all = _normalize_status(obj_all)
    fld_all = _normalize_status(fld_all)

    run_all = _filter_success(run_all)
    obj_all = _filter_success(obj_all)
    fld_all = _filter_success(fld_all)

    # Numeric conversion.
    if "best_saving_pct_total_site" in run_all.columns:
        run_all["best_saving_pct_total_site"] = pd.to_numeric(
            run_all["best_saving_pct_total_site"], errors="coerce"
        )
    if "iterations_executed" in run_all.columns:
        run_all["iterations_executed"] = pd.to_numeric(run_all["iterations_executed"], errors="coerce")
        # Effective iterations exclude the baseline simulation (iteration 0)
        run_all["iterations_effective"] = run_all["iterations_executed"] - 1
        run_all["iterations_effective"] = run_all["iterations_effective"].where(
            run_all["iterations_effective"] >= 0, 0
        )
    obj_all["frequency"] = pd.to_numeric(obj_all.get("frequency"), errors="coerce")
    fld_all["frequency"] = pd.to_numeric(fld_all.get("frequency"), errors="coerce")

    # Apply building name mapping to use short display names
    for df in (run_all, obj_all, fld_all):
        df["building_name"] = df["building_name"].astype(str).map(lambda x: BUILDING_NAME_MAP.get(x, x))

    # Outpatient workbook has one failed final iteration; its object/field frequencies are one count too high.
    outpatient_mask_obj = obj_all["building_name"].astype(str) == "Outpatient Healthcare"
    outpatient_mask_fld = fld_all["building_name"].astype(str) == "Outpatient Healthcare"
    if outpatient_mask_obj.any():
        obj_all.loc[outpatient_mask_obj, "frequency"] = (
            obj_all.loc[outpatient_mask_obj, "frequency"] - 1
        ).clip(lower=0)
    if outpatient_mask_fld.any():
        fld_all.loc[outpatient_mask_fld, "frequency"] = (
            fld_all.loc[outpatient_mask_fld, "frequency"] - 1
        ).clip(lower=0)

    # Create run key for robust merging.
    for df in (run_all, obj_all, fld_all):
        for col in ("building_name", "run_tag", "workflow_id"):
            if col not in df.columns:
                df[col] = np.nan
        df["building_name"] = df["building_name"].astype(str)
        df["run_tag"] = df["run_tag"].astype(str)
        df["workflow_id"] = df["workflow_id"].astype(str)
        df["run_key"] = df["building_name"] + "|" + df["run_tag"] + "|" + df["workflow_id"]

    run_all["run_order"] = run_all["run_tag"].apply(_extract_run_order)
    obj_all["run_order"] = obj_all["run_tag"].apply(_extract_run_order)
    fld_all["run_order"] = fld_all["run_tag"].apply(_extract_run_order)

    obj_all = _normalize_frequency_by_iterations(obj_all, run_all)
    fld_all = _normalize_frequency_by_iterations(fld_all, run_all)

    return {
        "run_summary": run_all,
        "object_frequency": obj_all,
        "field_frequency": fld_all,
    }


def _set_plot_style() -> None:
    plt.style.use("seaborn-v0_8-whitegrid")
    plt.rcParams["figure.dpi"] = 140
    plt.rcParams["savefig.dpi"] = 180
    plt.rcParams["axes.labelsize"] = 14
    plt.rcParams["axes.titlesize"] = 14
    plt.rcParams["xtick.labelsize"] = 11
    plt.rcParams["ytick.labelsize"] = 11
    plt.rcParams["legend.fontsize"] = 9
    # Chinese font fallback chain.
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False


def _display_item_label(item_col: str) -> str:
    if item_col == "object_type":
        return "Object"
    if item_col == "object_field":
        return "Object Field"
    return str(item_col)


def _prepare_heatmap_frequency_df(freq_df: pd.DataFrame, item_col: str) -> pd.DataFrame:
    plot_df = freq_df[["building_name", item_col, "frequency"]].copy()
    plot_df[item_col] = (
        plot_df[item_col]
        .astype("string")
        .fillna("(missing)")
        .str.strip()
        .replace("", "(missing)")
    )
    return plot_df


EXCLUDED_HEATMAP_OBJECT_TYPES = {
    "ELECTRICEQUIPMENT",
    "LIGHTS",
    "MATERIAL",
    "MATERIAL:NOMASS",
    "ZONEINFILTRATION:DESIGNFLOWRATE",
    "DESIGNSPECIFICATION:OUTDOORAIR",
    "WINDOWMATERIAL:SIMPLEGLAZINGSYSTEM",
    "WINDOWMATERIAL:GLAZING",
    "PEOPLE",
}


def _normalize_heatmap_object_type_name(value: object) -> str:
    text = str(value).strip().upper().replace("：", ":")
    return re.sub(r"\s+", "", text)


def _filter_heatmap_frequency_df(
    freq_df: pd.DataFrame,
    item_col: str,
    excluded_object_types: set[str] | None = None,
) -> pd.DataFrame:
    plot_df = _prepare_heatmap_frequency_df(freq_df, item_col)
    if plot_df.empty or not excluded_object_types:
        return plot_df

    excluded_object_types = {
        _normalize_heatmap_object_type_name(item) for item in excluded_object_types
    }
    if item_col == "object_type":
        normalized_item = plot_df[item_col].map(_normalize_heatmap_object_type_name)
        mask = ~normalized_item.isin(excluded_object_types)
        return plot_df.loc[mask].copy()

    normalized_prefix = plot_df[item_col].astype(str).str.split(".", n=1).str[0].map(
        _normalize_heatmap_object_type_name
    )
    mask = ~normalized_prefix.isin(excluded_object_types)
    return plot_df.loc[mask].copy()


def plot_iterations_distribution(run_df: pd.DataFrame, out_file: Path) -> None:
    """Plot building-level average effective iterations (iterations_executed - 1)."""
    if "iterations_effective" not in run_df.columns:
        return

    plot_df = run_df[["building_name", "run_tag", "iterations_effective"]].drop_duplicates().copy()
    plot_df["iterations_effective"] = pd.to_numeric(plot_df["iterations_effective"], errors="coerce")
    plot_df = plot_df.dropna(subset=["iterations_effective"])
    if plot_df.empty:
        return

    building_mean = plot_df.groupby("building_name", as_index=False)["iterations_effective"].mean()
    building_mean = building_mean.sort_values("building_name", key=lambda s: s.map(lambda b: _building_order_key(b)[0]))

    fig, ax = plt.subplots(figsize=(14, 6))
    buildings = building_mean["building_name"].tolist()

    # Generate color gradient from blue to red for buildings
    building_color_map = _building_colors(buildings)
    bar_colors = [building_color_map[b] for b in buildings]

    x = np.arange(len(buildings))
    y = building_mean["iterations_effective"].to_numpy(dtype=float)
    bars = ax.bar(
        x,
        y,
        width=0.8,
        color=bar_colors,
        alpha=0.4,
        zorder=2,
    )

    ax.set_xticks(x)
    ax.set_xticklabels([_wrap_label(b, width=15) for b in buildings], rotation=45, ha="right", fontsize=10)
    ax.set_xlabel("Building")
    ax.set_ylabel("Mean Iterations (excluding baseline)")
    # dynamic integer y-axis upper bound
    try:
        y_max = int(np.nanmax(y)) if not np.isnan(np.nanmax(y)) else 0
    except Exception:
        y_max = 0
    y_ub = max(8, y_max)
    ax.set_ylim(0, y_ub * 1.05)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.grid(axis="y", linestyle="--", linewidth=0.8, alpha=0.5)
    ax.grid(axis="x", visible=False)
    
    # Add value labels on bars
    for p in bars:
        height = p.get_height()
        if not np.isnan(height) and height > 0:
            ax.text(
                p.get_x() + p.get_width() / 2.,
                height,
                f"{int(round(height))}",
                ha="center",
                va="bottom",
                fontsize=11,
            )
    
    fig.tight_layout()
    _save_figure(fig, out_file)


def plot_building_field_heatmap(
    fld_df: pd.DataFrame,
    out_file: Path,
    excluded_object_types: set[str] | None = None,
    split_parts: int = 1,
) -> None:
    """Plot building vs field frequency heatmap."""
    plot_df = _filter_heatmap_frequency_df(fld_df, "object_field", excluded_object_types=excluded_object_types)
    if plot_df.empty:
        return

    pivot = plot_df.pivot_table(
        index="object_field",
        columns="building_name",
        values="frequency",
        aggfunc="mean",
        fill_value=0.0,
    )
    if pivot.empty:
        return

    pivot = pivot.loc[pivot.sum(axis=1).sort_values(ascending=False).index]

    if split_parts > 1:
        pivot_chunks = _split_pivot_rows(pivot, split_parts)
        total_parts = len(pivot_chunks)
        for idx, chunk in enumerate(pivot_chunks, start=1):
            part_path = out_file.with_name(f"{out_file.stem}_part{idx}_of_{total_parts}{out_file.suffix}")
            fig_height = max(6, len(chunk.index) * 0.9)
            fig, ax = plt.subplots(figsize=(max(14, len(chunk.columns) * 1.8), fig_height))
            annot = _percent_annot_df(chunk)
            sns.heatmap(
                chunk,
                cmap=_blue_red_cmap(),
                ax=ax,
                annot=annot,
                fmt="",
                annot_kws={"size": 11, "color": "black"},
                cbar_kws={"label": "Normalized Frequency (%)"},
            )
            ax.set_xlabel("Building", fontsize=16)
            ax.set_ylabel("Object Field", fontsize=16)
            wrapped_y = [_wrap_label(t.get_text(), width=18) for t in ax.get_yticklabels()]
            ax.set_yticklabels(wrapped_y, rotation=0, fontsize=11)
            wrapped_x = [_wrap_building_label(t.get_text()) for t in ax.get_xticklabels()]
            ax.set_xticklabels(wrapped_x, rotation=0, ha="center", fontsize=12)
            ax.set_title(f"Filtered field heatmap ({idx}/{total_parts})", fontsize=14)
            _save_figure(fig, part_path)
        return

    annot = _percent_annot_df(pivot)
    fig, ax = plt.subplots(figsize=(max(14, len(pivot.columns) * 1.8), max(8, len(pivot.index) * 0.8)))
    sns.heatmap(
        pivot,
        cmap=_blue_red_cmap(),
        ax=ax,
        annot=annot,
        fmt="",
        annot_kws={"size": 11, "color": "black"},
        cbar_kws={"label": "Normalized Frequency (%)"},
    )
    ax.set_xlabel("Building", fontsize=16)
    ax.set_ylabel("Object Field", fontsize=16)
    wrapped_y = [_wrap_label(t.get_text(), width=18) for t in ax.get_yticklabels()]
    ax.set_yticklabels(wrapped_y, rotation=0, fontsize=11)
    wrapped_x = [_wrap_building_label(t.get_text()) for t in ax.get_xticklabels()]
    ax.set_xticklabels(wrapped_x, rotation=0, ha="center", fontsize=12)
    _save_figure(fig, out_file)


def plot_building_object_heatmap(
    obj_df: pd.DataFrame,
    out_file: Path,
    excluded_object_types: set[str] | None = None,
) -> None:
    """Plot building vs object frequency heatmap."""
    plot_df = _filter_heatmap_frequency_df(obj_df, "object_type", excluded_object_types=excluded_object_types)
    if plot_df.empty:
        return

    pivot = plot_df.pivot_table(
        index="object_type",
        columns="building_name",
        values="frequency",
        aggfunc="mean",
        fill_value=0.0,
    )
    if pivot.empty:
        return

    pivot = pivot.loc[pivot.sum(axis=1).sort_values(ascending=False).index]

    annot = _percent_annot_df(pivot)
    fig, ax = plt.subplots(figsize=(max(14, len(pivot.columns) * 1.8), max(8, len(pivot.index) * 0.8)))
    sns.heatmap(
        pivot,
        cmap=_blue_red_cmap(),
        ax=ax,
        annot=annot,
        fmt="",
        annot_kws={"size": 11, "color": "black"},
        cbar_kws={"label": "Normalized Frequency (%)"},
    )
    ax.set_xlabel("Building", fontsize=16)
    ax.set_ylabel("Object", fontsize=16)
    wrapped_y = [_wrap_label(t.get_text(), width=18) for t in ax.get_yticklabels()]
    ax.set_yticklabels(wrapped_y, rotation=0, fontsize=11)
    wrapped_x = [_wrap_building_label(t.get_text()) for t in ax.get_xticklabels()]
    ax.set_xticklabels(wrapped_x, rotation=0, ha="center", fontsize=12)
    _save_figure(fig, out_file)


def plot_building_top_bar(freq_df: pd.DataFrame, item_col: str, building: str, out_file: Path, top_n: int) -> None:
    """Plot top items by mean normalized frequency for one building."""
    building_df = freq_df[freq_df["building_name"] == building].copy()
    if building_df.empty or item_col not in building_df.columns:
        return

    agg = (
        building_df.groupby(item_col, as_index=False)["frequency"]
        .mean()
        .sort_values("frequency", ascending=False)
        .head(top_n)
    )
    if agg.empty:
        return

    fig, ax = plt.subplots(figsize=(10, 6))
    bar_colors = _red_blue_palette(len(agg))
    sns.barplot(
        data=agg,
        y=item_col,
        x="frequency",
        hue=item_col,
        legend=False,
        ax=ax,
        palette=bar_colors,
    )
    display_label = _display_item_label(item_col)
    ax.set_xlabel("Mean Normalized Frequency (%)")
    ax.set_ylabel(display_label)
    fig.tight_layout()
    _save_figure(fig, out_file)


def export_convergence_metrics(run_df: pd.DataFrame, out_dir: Path) -> None:
    """Export convergence metrics to CSV."""
    # Use effective iterations (iterations_executed - 1) for reporting
    if "iterations_effective" in run_df.columns:
        metrics = run_df[["building_name", "iterations_effective", "best_saving_pct_total_site"]].drop_duplicates().copy()
        metrics = metrics.dropna(subset=["iterations_effective", "best_saving_pct_total_site"])
        metrics = metrics.rename(columns={"iterations_effective": "iterations_executed_effective"})
    else:
        metrics = run_df[["building_name", "iterations_executed", "best_saving_pct_total_site"]].drop_duplicates().copy()
        metrics = metrics.dropna(subset=["iterations_executed", "best_saving_pct_total_site"])

    if not metrics.empty:
        metrics.to_csv(out_dir / "convergence_metrics.csv", index=False, encoding="utf-8-sig")

        iter_col = "iterations_executed_effective" if "iterations_executed_effective" in metrics.columns else "iterations_executed"
        building_summary = metrics.groupby("building_name").agg({
            iter_col: ["min", "max", "mean"],
            "best_saving_pct_total_site": ["min", "max", "mean"],
        }).reset_index()
        building_summary.columns = ["building_name", "iters_min", "iters_max", "iters_mean", "saving_min", "saving_max", "saving_mean"]
        building_summary.to_csv(out_dir / "building_convergence_summary.csv", index=False, encoding="utf-8-sig")


def generate_supplementary_plots(data: Dict[str, pd.DataFrame], output_dir: Path, top_n: int) -> None:
    """Generate all supplementary analysis plots."""
    run_df = data["run_summary"].copy()
    obj_df = data["object_frequency"].copy()
    fld_df = data["field_frequency"].copy()

    _safe_mkdir(output_dir)
    convergence_dir = output_dir / "convergence"
    building_dir = output_dir / "building_analysis"
    per_building_dir = output_dir / "building_profiles"
    _safe_mkdir(convergence_dir)
    _safe_mkdir(building_dir)
    _safe_mkdir(per_building_dir)

    # Convergence analysis plots
    print("[PLOT] Generating iterations distribution...")
    plot_iterations_distribution(run_df, convergence_dir / "iterations_distribution.png")
    
    # Building-level analysis plots (equivalent to climate zone analysis in vis v2)
    print("[PLOT] Generating building vs field heatmap...")
    plot_building_field_heatmap(fld_df, building_dir / "building_field_heatmap.png")

    print("[PLOT] Generating filtered building vs field heatmap...")
    plot_building_field_heatmap(
        fld_df,
        building_dir / "building_field_heatmap_filtered.png",
        excluded_object_types=EXCLUDED_HEATMAP_OBJECT_TYPES,
        split_parts=3,
    )
    
    print("[PLOT] Generating building vs object heatmap...")
    plot_building_object_heatmap(obj_df, building_dir / "building_object_heatmap.png")

    print("[PLOT] Generating filtered building vs object heatmap...")
    plot_building_object_heatmap(
        obj_df,
        building_dir / "building_object_heatmap_filtered.png",
        excluded_object_types=EXCLUDED_HEATMAP_OBJECT_TYPES,
    )
    
    # Export metrics
    print("[CSV] Exporting convergence metrics...")
    export_convergence_metrics(run_df, convergence_dir)

    # Per-building supplementary plots
    buildings = sorted(set(run_df["building_name"].dropna().astype(str).tolist()), key=lambda b: _building_order_key(b)[1])
    for building in buildings:
        building_profile_dir = per_building_dir / building
        _safe_mkdir(building_profile_dir)

        print(f"[PLOT] Generating per-building plots for: {building}")
        plot_building_top_bar(obj_df, "object_type", building, building_profile_dir / "object_top_bar.png", top_n=min(15, top_n))
        plot_building_top_bar(fld_df, "object_field", building, building_profile_dir / "field_top_bar.png", top_n=min(20, top_n))
    
    print(f"[OK] All supplementary plots and metrics exported to: {output_dir}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convergence and building analysis for Case-result optimization Excel reports.")
    parser.add_argument(
        "--root",
        type=str,
        default="Case-result",
        help="Root folder containing building subfolders with *_统计汇总.xlsx",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="figures/vis_v3",
        help="Output directory for figures and CSV summaries",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=20,
        help="Top N items for per-building bar charts",
    )
    return parser.parse_args()


def main() -> None:
    _set_plot_style()
    args = parse_args()

    root_dir = Path(args.root)
    output_dir = Path(args.output)

    if not root_dir.exists():
        raise FileNotFoundError(f"Input root does not exist: {root_dir}")

    data = load_all_data(root_dir)
    generate_supplementary_plots(data, output_dir=output_dir, top_n=args.top_n)


if __name__ == "__main__":
    main()
