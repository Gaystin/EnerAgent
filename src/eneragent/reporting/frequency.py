"""Frequency data ordering used by the Excel reporting layer."""
from __future__ import annotations

from collections.abc import Mapping


def sort_frequency_items(frequency: Mapping[str, int]) -> list[tuple[str, int]]:
    return sorted(frequency.items(), key=lambda item: (-item[1], item[0]))


def sort_iteration_frequency_items(
    frequency_by_iteration: Mapping[str, Mapping[str, int]],
) -> list[tuple[str, Mapping[str, int]]]:
    return sorted(
        frequency_by_iteration.items(),
        key=lambda item: int(item[0]) if str(item[0]).isdigit() else 10**9,
    )
