"""Decision plan-repair feedback formatting."""


def format_repair_feedback(reason: str) -> str:
    return str(reason or "").strip()
