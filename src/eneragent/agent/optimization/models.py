"""Optimization Agent request and result contracts."""
from __future__ import annotations

from typing import Any, TypedDict


class OptimizationRequest(TypedDict, total=False):
    source_idf_path: str
    output_idf_path: str
    plan: dict[str, Any]
    knowledge: dict[str, Any]
    workflow_context: dict[str, Any]


class AppliedModification(TypedDict, total=False):
    type: str
    name: str
    field: str
    old_value: Any
    value: Any
    coefficient: float | None


class RejectedModification(TypedDict, total=False):
    type: str
    name: str
    field: str
    reason: str


class OptimizationResult(TypedDict, total=False):
    success: bool
    output_idf_path: str
    applied_modifications: list[AppliedModification]
    rejected_modifications: list[RejectedModification]
    warnings: list[str]
