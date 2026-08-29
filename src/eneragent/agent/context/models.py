"""Context Agent history, effectiveness, and frequency contracts."""
from __future__ import annotations

from typing import Any, TypedDict


class FieldEffectiveness(TypedDict, total=False):
    uses: int
    total_delta_kwh: float


class FrequencySummary(TypedDict, total=False):
    object_frequency: dict[str, int]
    field_frequency: dict[str, int]
    object_frequency_by_iteration: dict[str, dict[str, int]]
    field_frequency_by_iteration: dict[str, dict[str, int]]


class DecisionContext(TypedDict, total=False):
    iteration_history: list[dict[str, Any]]
    current_saving_pct: float
    target_gap_pct: float
    last_round_fields: set[str]
    field_frequency: dict[str, int]
    field_effectiveness: dict[str, FieldEffectiveness]
    rejected_fields: set[str]
    directive: str
