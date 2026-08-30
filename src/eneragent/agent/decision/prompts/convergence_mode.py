"""Convergence mode prompt access."""
from .system import build_system_prompt


def build_convergence_system_prompt() -> str:
    return build_system_prompt("convergence", None)
