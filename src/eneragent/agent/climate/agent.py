"""Climate Agent: EPW context and building-mode analysis."""
from __future__ import annotations

import os

from .building_mode import BuildingModeAnalysis
from .epw_parser import EPWParser
from .prompts import format_climate_directive, format_climate_error


class ClimateAdaptationAgent(EPWParser):
    def build_directive(self, epw_path: str, city_name: str | None = None) -> str:
        try:
            snapshot = self._parse_epw(epw_path=epw_path, city_name=city_name)
        except Exception as exc:
            fallback_city = city_name or os.path.splitext(os.path.basename(epw_path))[0]
            return format_climate_error(fallback_city, exc)
        return format_climate_directive(snapshot)


class ClimateAgent(BuildingModeAnalysis):
    def initialize_climate_agent(self) -> None:
        self.climate_adaptation_agent = ClimateAdaptationAgent()
        self.current_building_mode = "冷热均衡"
        self.current_heating_to_cooling_ratio = None
        self.initial_sizing_temperature_baselines = {}
        self._building_mode_cached = False
