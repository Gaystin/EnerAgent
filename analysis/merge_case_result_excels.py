from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


def _find_excel_files(root: Path) -> list[Path]:
    files = []
    for folder in sorted([p for p in root.iterdir() if p.is_dir()], key=lambda p: p.name.lower()):
        for path in sorted(folder.glob("*.xlsx"), key=lambda p: p.name.lower()):
            if path.name.startswith("~$"):
                continue
            files.append(path)
    return sorted(files, key=lambda p: str(p).lower())


def merge_case_result_excels(source_root: Path, output_file: Path) -> Path:
    if not source_root.exists() or not source_root.is_dir():
        raise FileNotFoundError(f"Case-result directory not found: {source_root}")

    excel_files = _find_excel_files(source_root)
    if not excel_files:
        raise FileNotFoundError(f"No xlsx files found under: {source_root}")

    frames: list[pd.DataFrame] = []
    skipped: list[tuple[Path, str]] = []

    for excel_path in excel_files:
        try:
            df = pd.read_excel(excel_path, sheet_name=0)
        except Exception as exc:
            skipped.append((excel_path, str(exc)))
            continue

        building_name = excel_path.parent.name
        df.insert(0, "建筑名称", building_name)
        frames.append(df)

    if not frames:
        details = "; ".join(f"{path}: {reason}" for path, reason in skipped[:5])
        raise RuntimeError(f"All xlsx files failed to read. {details}")

    merged = pd.concat(frames, ignore_index=True)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        merged.to_excel(writer, sheet_name="Sheet1", index=False)

    if skipped:
        print(f"Skipped {len(skipped)} files due to read errors.")
        for path, reason in skipped[:5]:
            print(f"  - {path}: {reason}")

    print(f"Merged {len(frames)} workbook(s) into: {output_file}")
    return output_file


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Merge Sheet1 from every xlsx under Case-result into one workbook."
    )
    parser.add_argument(
        "--source-root",
        default="Case-result",
        help="Root folder containing building subfolders. Default: Case-result",
    )
    parser.add_argument(
        "--output",
        default="Case-result/merged_case_result.xlsx",
        help="Output xlsx file path. Default: Case-result/merged_case_result.xlsx",
    )
    args = parser.parse_args()

    source_root = Path(args.source_root)
    output_file = Path(args.output)
    merge_case_result_excels(source_root, output_file)


if __name__ == "__main__":
    main()