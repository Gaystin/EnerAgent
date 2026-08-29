"""Decision Agent input, plan, validation, and repair contracts."""
from __future__ import annotations

from typing import Any, TypedDict


class DecisionRequest(TypedDict, total=False):
    metrics: dict[str, float]
    knowledge_context: dict[str, Any]
    climate_context: dict[str, Any]
    decision_context: dict[str, Any]
    optimization_mode: str


class ParameterModification(TypedDict, total=False):
    object_type: str
    name_filter: str | None
    apply_to_all: bool
    fields: dict[str, Any]


class OptimizationPlan(TypedDict, total=False):
    reasoning: str
    confidence: str
    clarification_needed: bool
    modifications: list[ParameterModification]


class PlanValidationResult(TypedDict, total=False):
    valid: bool
    reason: str | None


class PlanRepairRecord(TypedDict, total=False):
    attempt: int
    phase: str
    reason: str | None
    plan: OptimizationPlan
