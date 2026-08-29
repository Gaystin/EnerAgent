from __future__ import annotations

import os
from typing import Dict, Optional

from .models import ClimateSnapshot


class EPWParser:
    def __init__(self) -> None:
        self._cache: Dict[str, ClimateSnapshot] = {}

    @staticmethod
    def _safe_float(value: str) -> Optional[float]:
        try:
            return float(str(value).strip())
        except Exception:
            return None

    def _parse_epw(self, epw_path: str, city_name: Optional[str] = None) -> ClimateSnapshot:
        cache_key = f"{os.path.abspath(epw_path)}::{city_name or ''}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        fallback_city = city_name or os.path.splitext(os.path.basename(epw_path))[0]

        latitude = None
        longitude = None
        elevation_m = None
        db_values = []
        rh_values = []
        winter_db_values = []
        summer_db_values = []
        hdd18 = 0.0
        cdd26 = 0.0

        with open(epw_path, "r", encoding="utf-8", errors="replace") as f:
            header = f.readline().strip().split(",")
            # EPW LOCATION: LOCATION,City,State,Country,Data Source,WMO,Lat,Lon,TZ,Elevation
            if len(header) >= 10 and str(header[0]).strip().upper() == "LOCATION":
                header_city = str(header[1]).strip()
                if header_city:
                    fallback_city = city_name or header_city
                latitude = self._safe_float(header[6])
                longitude = self._safe_float(header[7])
                elevation_m = self._safe_float(header[9])

            for _ in range(7):
                f.readline()

            for line in f:
                cols = line.strip().split(",")
                if len(cols) < 9:
                    continue

                month = self._safe_float(cols[1])
                db = self._safe_float(cols[6])  # Dry Bulb Temperature
                rh = self._safe_float(cols[8])  # Relative Humidity
                if db is None:
                    continue

                db_values.append(db)
                if rh is not None:
                    rh_values.append(rh)

                if month in (12.0, 1.0, 2.0):
                    winter_db_values.append(db)
                elif month in (6.0, 7.0, 8.0):
                    summer_db_values.append(db)

                hdd18 += max(0.0, 18.0 - db) / 24.0
                cdd26 += max(0.0, db - 26.0) / 24.0

        def _mean(values):
            if not values:
                return None
            return sum(values) / len(values)

        snapshot = ClimateSnapshot(
            city_name=fallback_city,
            latitude=latitude,
            longitude=longitude,
            elevation_m=elevation_m,
            annual_mean_db_c=_mean(db_values),
            annual_mean_rh_pct=_mean(rh_values),
            annual_hdd18_c_day=hdd18,
            annual_cdd26_c_day=cdd26,
            winter_mean_db_c=_mean(winter_db_values),
            summer_mean_db_c=_mean(summer_db_values),
        )
        self._cache[cache_key] = snapshot
        return snapshot
