"""Decision retry feedback formatting."""


def format_retry_feedback(reason: str) -> str:
    return str(reason or "").strip()
