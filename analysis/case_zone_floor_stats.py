from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Iterable, List, Optional, Sequence


def _strip_inline_comment(line: str) -> str:
    return line.split("!", 1)[0].strip()


def _parse_float(text: str) -> Optional[float]:
    try:
        return float(text.strip())
    except Exception:
        return None


def _iter_idf_blocks(idf_path: Path) -> Iterable[str]:
    text = idf_path.read_text(encoding="utf-8", errors="replace")
    buffer: List[str] = []

    for line in text.splitlines():
        cleaned = _strip_inline_comment(line)
        if not cleaned:
            continue

        buffer.append(cleaned)
        if ";" in cleaned:
            block = " ".join(buffer).split(";", 1)[0].strip()
            if block:
                yield block
            buffer = []


def analyze_idf(idf_path: Path) -> dict:
    zone_count = 0
    building_story_count = 0
    zone_z_origins = set()

    for block in _iter_idf_blocks(idf_path):
        parts = [part.strip() for part in block.split(",")]
        if not parts:
            continue

        object_type = parts[0].upper()

        if object_type == "ZONE":
            zone_count += 1
            if len(parts) > 5:
                z_origin = _parse_float(parts[5])
                if z_origin is not None:
                    zone_z_origins.add(round(z_origin, 6))

        elif object_type == "BUILDINGSTORY":
            building_story_count += 1

    if building_story_count > 0:
        floor_count = building_story_count
        floor_method = "BuildingStory"
    else:
        floor_count = max(len(zone_z_origins), 1 if zone_count > 0 else 0)
        floor_method = "Zone.Z Origin"

    return {
        "idf_file": idf_path.name,
        "zone_count": zone_count,
        "floor_count": floor_count,
        "floor_method": floor_method,
    }


def _collect_idfs(case_dir: Path) -> List[Path]:
    return sorted(case_dir.glob("*.idf"), key=lambda p: p.name.lower())


def _print_rows(rows: Sequence[dict]) -> None:
    headers = ["idf_file", "zone_count", "floor_count", "floor_method"]
    widths = {key: len(key) for key in headers}
    for row in rows:
        for key in headers:
            widths[key] = max(widths[key], len(str(row[key])))

    header_line = " | ".join(key.ljust(widths[key]) for key in headers)
    separator = "-+-".join("-" * widths[key] for key in headers)
    print(header_line)
    print(separator)
    for row in rows:
        print(
            " | ".join(
                str(row[key]).ljust(widths[key]) if key in {"idf_file", "floor_method"}
                else str(row[key]).rjust(widths[key])
                for key in headers
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Count Zone and Floor numbers for every IDF under Case/."
    )
    parser.add_argument(
        "--case-dir",
        default="Case",
        help="Folder containing IDF files. Default: Case",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional CSV output path. If omitted, only prints the table.",
    )
    args = parser.parse_args()

    case_dir = Path(args.case_dir)
    if not case_dir.exists():
        raise FileNotFoundError(f"Case directory not found: {case_dir}")

    idf_files = _collect_idfs(case_dir)
    if not idf_files:
        raise FileNotFoundError(f"No IDF files found in: {case_dir}")

    rows = [analyze_idf(idf_path) for idf_path in idf_files]
    _print_rows(rows)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["idf_file", "zone_count", "floor_count", "floor_method"],
            )
            writer.writeheader()
            writer.writerows(rows)
        print(f"\nCSV saved to: {output_path}")


if __name__ == "__main__":
    main()