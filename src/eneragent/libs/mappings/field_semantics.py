from typing import Dict

from . import load_mapping


def build_field_semantics() -> Dict[str, Dict[str, Dict]]:
    return load_mapping("field_semantics.json")
