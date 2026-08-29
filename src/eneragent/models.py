"""Shared value objects passed between EnerAgent components."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EnergyMetrics:
    total_site_energy_kwh: float = 0.0
    eui_kwh_per_m2: float = 0.0
    total_cooling_kwh: float = 0.0
    total_heating_kwh: float = 0.0
    total_cooling_kwh_per_m2: float = 0.0
    total_heating_kwh_per_m2: float = 0.0


@dataclass(frozen=True)
class WorkflowEvent:
    event_type: str
    workflow_id: str | None = None
    iteration: int | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OptimizationArtifact:
    idf_path: Path
    metrics: EnergyMetrics
