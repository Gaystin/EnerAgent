"""EnergyPlus mapping data package."""
import json
from importlib.resources import files
from typing import Any, Dict


def load_mapping(filename: str) -> Dict[str, Any]:
    resource = files(__package__).joinpath("data").joinpath(filename)
    with resource.open("r", encoding="utf-8") as mapping_file:
        return json.load(mapping_file)
