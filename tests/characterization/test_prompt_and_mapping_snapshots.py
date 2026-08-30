"""Golden hashes lock the original prompt text and mapping data."""
import hashlib
import json

import pytest

from eneragent.agent.decision.prompts import build_system_prompt, build_user_prompt
from eneragent.knowledge.value_rules import is_numeric_value, is_special_value
from eneragent.libs.mappings.registry import (
    build_field_keyword_mapping,
    build_field_semantics,
    build_keyword_mapping,
)


def _text_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _mapping_hash(value: dict) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return _text_hash(text)


def _user_prompt(mode: str) -> str:
    return build_user_prompt(
        user_request="测试优化",
        kb_context={"user_intent": {"likely_goals": [], "possible_actions": []}, "candidates": []},
        field_usage_summary="暂无历史",
        min_categories=2,
        min_modifications=3,
        max_modifications=6,
        enable_novelty_constraints=True,
        base_novelty_directive="测试上下文",
        optimization_mode=mode,
        is_numeric_value=is_numeric_value,
        is_special_value=is_special_value,
    )


def test_system_prompts_match_original_text() -> None:
    assert _text_hash(build_system_prompt("target", 50.0)) == "80bba4029390d8bb02fd0da3e81e0f2056c907be8804a4d6d54fc1958a8f5f4c"
    assert _text_hash(build_system_prompt("convergence", None)) == "13d1e899b4edd549584fdba0fd2c81fd5a42a3e59d5d5992a366dbcb30a263d0"


def test_target_system_prompt_uses_configured_saving_target() -> None:
    prompt = build_system_prompt("target", target_saving_pct=30.0)

    assert "- 总建筑能耗降低 ≥30%" in prompt
    assert "- 总建筑能耗降低 ≥50%" not in prompt


def test_target_system_prompt_requires_explicit_saving_target() -> None:
    with pytest.raises(ValueError, match="target_saving_pct is required for target mode"):
        build_system_prompt("target", None)


def test_user_prompts_match_original_text() -> None:
    assert _text_hash(_user_prompt("target")) == "6143a9d7042257379e0cdebbbc0528f1b4ed8e10cf33315bd69b1229b5593a05"
    assert _text_hash(_user_prompt("convergence")) == "308320c3a7d21a462a355909f61f71d6f10da150fbeb90de3ff4d7cce3027422"


def test_mapping_data_matches_original_content() -> None:
    assert _mapping_hash(build_keyword_mapping()) == "fe0e38a50e907ea62dc2042d6b87ca1f7a5d7f7c8f45c4fa98fdaa82bbca226f"
    assert _mapping_hash(build_field_keyword_mapping()) == "39f8149c0667b060c999b7199091f0e1704ccd6e9182c5a5531393afeecf1ed0"
    assert _mapping_hash(build_field_semantics()) == "f85937c70962720486f649a29d3785e9c5a2e5f92f67487db71399aa0f13cd02"
