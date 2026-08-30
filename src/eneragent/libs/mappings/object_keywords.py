from typing import Dict, List

from . import load_mapping


def build_keyword_mapping() -> Dict[str, List[str]]:
    return load_mapping("object_keywords.json")
