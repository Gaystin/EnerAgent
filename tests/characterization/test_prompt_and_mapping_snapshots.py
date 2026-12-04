"""Golden hashes lock the expected prompt text and mapping data."""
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


def test_system_prompts_match_expected_text() -> None:
    assert _text_hash(build_system_prompt("target", 50.0)) == "7ff2f412546a21f51388a6f9eb734dede75848609e66fe0543bcd649b1356d2f"
    assert _text_hash(build_system_prompt("convergence", None)) == "52cfd5b85af1793a88732f257a8c71bbfd253f1e5d6f2dbca5191645fbf61876"


def test_target_system_prompt_uses_configured_saving_target() -> None:
    prompt = build_system_prompt("target", target_saving_pct=30.0)

    assert "- 总建筑能耗降低 ≥30%" in prompt
    assert "- 总建筑能耗降低 ≥50%" not in prompt


def test_target_system_prompt_requires_explicit_saving_target() -> None:
    with pytest.raises(ValueError, match="target_saving_pct is required for target mode"):
        build_system_prompt("target", None)


def test_user_prompts_match_expected_text() -> None:
    assert _text_hash(_user_prompt("target")) == "ea2eb273bd245439a6e3f87de44451d2775df7870cd9234208eafa386a25a4d1"
    assert _text_hash(_user_prompt("convergence")) == "fb1fc50a07d4219492dd7ca30e139ab5ad4cbfdab02647d07e463e207f509774"


def test_mapping_data_matches_expected_content() -> None:
    assert _mapping_hash(build_keyword_mapping()) == "4e5692ea543ff366f729d3bd6620808c1e6c7e374dcd453560bee8ac552b3f8e"
    assert _mapping_hash(build_field_keyword_mapping()) == "262138671c7f50630d0c68c15ee7a3e35bbc95738b76954e3ed1fe12f9456cc4"
    assert _mapping_hash(build_field_semantics()) == "9200bbc846987dbcdf48f41d82a3e77e72552049d82740669fb1b4f4ec03fcb4"
