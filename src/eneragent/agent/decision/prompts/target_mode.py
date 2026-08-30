"""Target-saving mode prompt access."""
from .system import build_system_prompt


def build_target_system_prompt(target_saving_pct: float) -> str:
    return build_system_prompt("target", target_saving_pct)
