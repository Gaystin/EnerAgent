"""Simulation Agent: EnergyPlus execution and metric extraction."""
from __future__ import annotations

import os

from eppy.modeleditor import IDF

from .runner import SimulationRunner
from .metrics import MetricsExtractor


class SimulationAgent(SimulationRunner, MetricsExtractor):
    def initialize_simulation_agent(self, idf_path: str, epw_path: str) -> None:
        for label, path in (("IDF", idf_path), ("EPW", epw_path)):
            if not os.path.exists(path):
                self.logger.error(f"{label}文件不存在: {path}")
                raise FileNotFoundError(f"{label} not found: {path}")

        self.eplus_exe = self._locate_energyplus()
        if not self.eplus_exe:
            self.logger.error("未找到EnergyPlus安装")
            raise RuntimeError("EnergyPlus not found")

        self.idd_path = os.path.join(os.path.dirname(self.eplus_exe), "Energy+.idd")
        if not os.path.isfile(self.idd_path):
            self.logger.error(f"IDD文件不存在: {self.idd_path}")
            raise FileNotFoundError(f"IDD not found: {self.idd_path}")

        try:
            IDF.setiddname(self.idd_path)
            self.base_idf = IDF(idf_path)
            self.logger.info("✓ IDF文件加载成功")
        except Exception as exc:
            self.logger.error(f"加载IDF失败: {exc}")
            raise
