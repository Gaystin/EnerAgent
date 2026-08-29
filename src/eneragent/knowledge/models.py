"""Knowledge-base object, field, and query-result contracts."""
from __future__ import annotations

from typing import Any, TypedDict


class FieldKnowledge(TypedDict, total=False):
    field_name: str
    description: str
    data_type: str
    units: str


class ObjectKnowledge(TypedDict, total=False):
    object_type: str
    description: str
    candidate_fields: list[FieldKnowledge]
    object_count: int


class KnowledgeContext(TypedDict, total=False):
    matched_objects: list[ObjectKnowledge]
    user_intent_analysis: dict[str, Any]
