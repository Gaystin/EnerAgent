"""Compute HDD18, CDD18, and their ratio for all EPW files in weather/."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass
class DegreeDayResult:
    city: str
    epw_path: Path
    hours: int
    hdd18_c_day: float
    cdd18_c_day: float
    hdd18_to_cdd18: Optional[float]


def _safe_float(value: str) -> Optional[float]:
    try:
        return float(str(value).strip())
    except Exception:
        return None


def compute_degree_days(epw_path: Path) -> DegreeDayResult:
    """Parse one EPW file and compute annual degree days."""

    lines = epw_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    if len(lines) < 9:
        raise ValueError(f"EPW file too short: {epw_path}")

    hdd18 = 0.0
    cdd18 = 0.0
    hours = 0

    for line in lines[8:]:
        parts = line.split(",")
        if len(parts) < 7:
            continue

        db = _safe_float(parts[6])
        if db is None:
            continue

        hdd18 += max(0.0, 18.0 - db) / 24.0
        cdd18 += max(0.0, db - 18.0) / 24.0
        hours += 1

    ratio = hdd18 / cdd18 if cdd18 > 0 else None
    return DegreeDayResult(
        city=epw_path.stem,
        epw_path=epw_path,
        hours=hours,
        hdd18_c_day=hdd18,
        cdd18_c_day=cdd18,
        hdd18_to_cdd18=ratio,
    )


def iter_epw_files(weather_dir: Path) -> Iterable[Path]:
    return sorted(weather_dir.glob("*.epw"))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compute HDD18, CDD18 and HDD18/CDD18 for all EPW files in a weather directory."
    )
    parser.add_argument("--weather-dir", type=Path, default=Path("weather"), help="Directory containing EPW files.")
    parser.add_argument("--out", type=Path, default=Path("analysis") / "weather_degree_days.csv", help="CSV output path.")
    args = parser.parse_args()

    weather_dir = args.weather_dir.resolve()
    out_path = args.out.resolve()

    if not weather_dir.exists():
        raise FileNotFoundError(f"Weather directory not found: {weather_dir}")

    results = [compute_degree_days(epw_path) for epw_path in iter_epw_files(weather_dir)]
    if not results:
        raise RuntimeError(f"No EPW files found in: {weather_dir}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["city", "epw_path", "hours", "hdd18_c_day", "cdd18_c_day", "hdd18_to_cdd18"])
        for item in results:
            writer.writerow([
                item.city,
                str(item.epw_path),
                item.hours,
                f"{item.hdd18_c_day:.4f}",
                f"{item.cdd18_c_day:.4f}",
                "" if item.hdd18_to_cdd18 is None else f"{item.hdd18_to_cdd18:.6f}",
            ])

    print(f"Saved: {out_path}")
    for item in results:
        ratio_text = "N/A" if item.hdd18_to_cdd18 is None else f"{item.hdd18_to_cdd18:.3f}"
        print(
            f"{item.city}: HDD18={item.hdd18_c_day:.2f} C-day, "
            f"CDD18={item.cdd18_c_day:.2f} C-day, HDD18/CDD18={ratio_text}"
        )


if __name__ == "__main__":
    main()