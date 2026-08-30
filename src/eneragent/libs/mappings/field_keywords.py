from typing import Dict, List

from . import load_mapping


def build_field_keyword_mapping() -> Dict[str, Dict[str, List[str]]]:
    return load_mapping("field_keywords.json")
