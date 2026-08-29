"""Climate Agent data contracts."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


BuildingMode = Literal["供暖主导", "制冷主导", "冷热均衡"]


@dataclass
class ClimateSnapshot:
    city_name: str
    latitude: float | None
    longitude: float | None
    elevation_m: float | None
    annual_mean_db_c: float | None
    annual_mean_rh_pct: float | None
    annual_hdd18_c_day: float | None
    annual_cdd26_c_day: float | None
    winter_mean_db_c: float | None
    summer_mean_db_c: float | None


@dataclass(frozen=True)
class ClimateContext:
    snapshot: ClimateSnapshot | None
    building_mode: BuildingMode
    heating_cooling_ratio: float | None
    directive: str
