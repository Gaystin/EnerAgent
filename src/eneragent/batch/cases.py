"""
Case single/batch optimization entry.

Purpose:
1. Reuse the same workflow implementation from main.py.
2. Allow selecting one IDF from Case/ by stem/name or index.
3. Export results to Case-result/<idf_stem>/ with the same format as main_task.py.
"""

import argparse
import os
import re
import traceback
from pathlib import Path
from typing import Dict, List, Optional


def _load_workflow_symbols():
    """Lazy import heavy workflow symbols so --list can run without eppy/openai runtime deps."""
    from main import EnergyPlusWorkflow  # pylint: disable=import-outside-toplevel
    from eneragent.reporting.excel import (  # pylint: disable=import-outside-toplevel
        _collect_run_export_rows,
        _export_city_xlsx,
    )

    return EnergyPlusWorkflow, _collect_run_export_rows, _export_city_xlsx


# =========================
# Config (can be changed)
# =========================
IDD_PATH = "Energy+v24.2.idd"
API_KEY_PATH = "api_key.txt"
WEATHER_PATH = os.path.join("weather", "Chicago.epw")
CITY_NAME = Path(WEATHER_PATH).stem

# Reuse main workflow mode: "target" or "convergence"
OPTIMIZATION_MODE = "convergence"

NUM_WORKFLOWS = 1
MAX_ITERATIONS: Optional[int] = None

CASE_ROOT = "Case"
OUTPUT_ROOT = "Case-result"

RUN_TAG = "run_01"

# --- New Configuration for Batch Running ---
# RUN_START_INDEX: 1-based index for the first IDF to run. e.g. 1 means the first IDF.
RUN_START_INDEX = 20
# RUN_END_INDEX: 1-based index for the last IDF to run. e.g. 3 means the third IDF.
RUN_END_INDEX = 20
# RUN_TIMES_PER_IDF: How many times to run each selected IDF.
RUN_TIMES_PER_IDF = 1
# -------------------------------------------


def _idf_sort_key(path_obj: Path):
    """Sort IDF by numeric stem first, then lexicographic stem."""
    stem = path_obj.stem
    if re.fullmatch(r"\d+", stem):
        return (0, int(stem))
    return (1, stem.lower())


def _build_empty_city_rows() -> Dict[str, list]:
    return {
        "run_summary": [],
        "round_details": [],
        "early_stop": [],
        "object_freq": [],
        "field_freq": [],
        "iteration_object_freq": [],
        "iteration_field_freq": [],
        "run_frequency_combined": [],
    }


def _validate_common_inputs() -> None:
    missing = []
    for p in (IDD_PATH, API_KEY_PATH, WEATHER_PATH, CASE_ROOT):
        if not os.path.exists(p):
            missing.append(p)
    if missing:
        raise FileNotFoundError("Missing required file/folder: " + ", ".join(missing))


def _collect_case_idfs(case_root: str) -> List[Path]:
    case_dir = Path(case_root)
    return sorted(case_dir.glob("*.idf"), key=_idf_sort_key)


def _resolve_selected_idfs(
    all_idfs: List[Path],
    target_stem: Optional[str],
    target_index: Optional[int],
    run_all: bool,
) -> List[Path]:
    if not all_idfs:
        return []

    # Highest priority: explicit stem/name from CLI
    if target_stem:
        key = target_stem.strip()
        if key.lower().endswith(".idf"):
            key = Path(key).stem
        matched = [p for p in all_idfs if p.stem == key]
        return matched

    # Second priority: explicit index from CLI
    if target_index is not None:
        idx = int(target_index)
        if idx < 1 or idx > len(all_idfs):
            return []
        return [all_idfs[idx - 1]]

    # Third priority: run all from CLI
    if run_all:
        return all_idfs
        
    # Default: Use RUN_START_INDEX and RUN_END_INDEX from config
    start_idx = max(1, RUN_START_INDEX)
    end_idx = min(len(all_idfs), RUN_END_INDEX)
    
    if start_idx > end_idx:
        return []
        
    return all_idfs[start_idx - 1 : end_idx]


def _print_available_idfs(all_idfs: List[Path]) -> None:
    print("\nAvailable IDFs in Case/:\n")
    for i, p in enumerate(all_idfs, 1):
        print(f"  [{i:02d}] {p.name}")


def _run_single_case(idf_path: Path, run_id: int = 1) -> bool:
    EnergyPlusWorkflow, _collect_run_export_rows, _export_city_xlsx = _load_workflow_symbols()

    idf_name = idf_path.stem
    # Include run_id in the output folder if we are running multiple times, or just use the root
    # To avoid overwriting, we can append run_id to the tag or output dir.
    # We will append run_id to the tag.
    current_run_tag = f"{RUN_TAG}_{run_id}"
    
    idf_output_root = Path(OUTPUT_ROOT) / idf_name / f"run{run_id}"
    idf_output_root.mkdir(parents=True, exist_ok=True)

    log_dir = str(idf_output_root / f"optimization_logs_并行_{CITY_NAME}")
    optimization_dir = str(idf_output_root / f"optimization_results_并行_{CITY_NAME}")
    plot_dir = str(idf_output_root / f"optimization_plot_并行_{CITY_NAME}")

    print("\n" + "-" * 100)
    print(f"Start: {idf_path}")
    print(f"Output: {idf_output_root}")
    print("-" * 100)

    city_rows = _build_empty_city_rows()
    optimizer = None

    try:
        optimizer = EnergyPlusWorkflow(
            idf_path=str(idf_path),
            idd_path=IDD_PATH,
            api_key_path=API_KEY_PATH,
            epw_path=WEATHER_PATH,
            city_name=CITY_NAME,
            optimization_mode=OPTIMIZATION_MODE,
            log_dir=log_dir,
            optimization_dir=optimization_dir,
            plot_dir=plot_dir,
            num_workflows=NUM_WORKFLOWS,
        )

        if MAX_ITERATIONS is None:
            optimizer.run_optimization_loop()
        else:
            optimizer.run_optimization_loop(max_iterations=int(MAX_ITERATIONS))

        run_rows = _collect_run_export_rows(
            city=CITY_NAME,
            run_tag=current_run_tag,
            optimizer=optimizer,
            run_status="success",
            error_message="",
        )
        for k in city_rows.keys():
            city_rows[k].extend(run_rows.get(k, []))

        summary_xlsx = _export_city_xlsx(str(idf_output_root), CITY_NAME, city_rows)
        print(f"OK: {idf_path.name}")
        print(f"XLSX: {summary_xlsx}")
        return True

    except Exception as e:
        run_rows = _collect_run_export_rows(
            city=CITY_NAME,
            run_tag=current_run_tag,
            optimizer=optimizer,
            run_status="failed",
            error_message=str(e),
        )
        for k in city_rows.keys():
            city_rows[k].extend(run_rows.get(k, []))

        try:
            summary_xlsx = _export_city_xlsx(str(idf_output_root), CITY_NAME, city_rows)
            print(f"FAILED: {idf_path.name}")
            print(f"ERROR: {e}")
            print(f"Failure XLSX exported: {summary_xlsx}")
        except Exception as export_e:
            print(f"FAILED: {idf_path.name}")
            print(f"ERROR: {e}")
            print(f"Also failed to export failure XLSX: {export_e}")

        traceback.print_exc()
        return False


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run workflow optimization for IDF(s) in Case/. "
            "Default: run first IDF only."
        )
    )
    parser.add_argument(
        "--idf",
        type=str,
        default=None,
        help="Target IDF file stem or filename under Case/ (e.g. 10360 or 10360.idf)",
    )
    parser.add_argument(
        "--index",
        type=int,
        default=None,
        help="1-based index in sorted Case/ IDF list",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run all IDFs in Case/",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List Case/ IDFs and exit",
    )
    return parser.parse_args()


def main() -> None:
    _validate_common_inputs()
    args = parse_args()

    all_idfs = _collect_case_idfs(CASE_ROOT)
    if not all_idfs:
        raise FileNotFoundError(f"No IDF found in {CASE_ROOT}/")

    if args.list:
        _print_available_idfs(all_idfs)
        return

    selected = _resolve_selected_idfs(
        all_idfs=all_idfs,
        target_stem=args.idf,
        target_index=args.index,
        run_all=bool(args.all),
    )

    if not selected:
        _print_available_idfs(all_idfs)
        raise ValueError("No IDF selected. Check --idf or --index.")

    os.makedirs(OUTPUT_ROOT, exist_ok=True)

    print("\n" + "=" * 100)
    print(f"Case total: {len(all_idfs)} | Selected: {len(selected)}")
    print(f"Output root: {OUTPUT_ROOT}")
    print("=" * 100)

    done = 0
    success = 0
    total_runs = len(selected) * RUN_TIMES_PER_IDF
    
    for idf_path in selected:
        for run_id in range(1, RUN_TIMES_PER_IDF + 1):
            done += 1
            print(f"\n--- Running {idf_path.name} (Run {run_id}/{RUN_TIMES_PER_IDF}) ---")
            ok = _run_single_case(idf_path, run_id)
            success += 1 if ok else 0
            print(f"Overall Progress: {done}/{total_runs}")

    print("\n" + "=" * 100)
    print(f"Finished. Success: {success}/{total_runs}")
    print(f"Result root: {OUTPUT_ROOT}")
    print("=" * 100)


if __name__ == "__main__":
    main()
