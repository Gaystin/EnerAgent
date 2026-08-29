"""Shared immutable result containers used by batch entry points."""
from __future__ import annotations

from typing import Dict


def build_empty_result_rows() -> Dict[str, list]:
    return {
        "run_summary": [],
        "round_details": [],
        "early_stop": [],
        "object_freq": [],
        "field_freq": [],
        "iteration_object_freq": [],
        "iteration_field_freq": [],
        "run_frequency_combined": [],
    }
