"""Deterministic identification rules for HVAC-related EnergyPlus objects."""
from __future__ import annotations


HVAC_OBJECT_PREFIXES = (
    "AIRLOOPHVAC", "BOILER:", "CHILLER:", "COIL:", "FAN:",
    "HEATEXCHANGER:", "PUMP:", "SETPOINTMANAGER:", "ZONEHVAC:",
)


def is_hvac_object_type(object_type: str) -> bool:
    normalized = str(object_type or "").upper().strip()
    return normalized.startswith(HVAC_OBJECT_PREFIXES)


class HVACRules:
    def _is_hvac_object_type(self, object_type: str) -> bool:
        return is_hvac_object_type(object_type)
