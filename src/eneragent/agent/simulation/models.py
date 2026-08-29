"""Simulation Agent input and output contracts."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict


@dataclass(frozen=True)
class SimulationRequest:
    idf_path: str
    epw_path: str
    output_dir: str
    workflow_id: str | None
    iteration: int


class SimulationErrorSummary(TypedDict, total=False):
    return_code: int
    message: str
    severe_lines: list[str]


class SimulationResult(TypedDict, total=False):
    success: bool
    metrics: dict[str, float]
    output_dir: str
    error_summary: SimulationErrorSummary
    duration_sec: float
