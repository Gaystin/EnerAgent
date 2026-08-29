from __future__ import annotations

import json
import re
from typing import Dict, Set


def extract_plan_field_keys(plan: Dict) -> Set[str]:
    """从LLM计划中提取标准化字段键集合 OBJECT.FIELD。"""
    keys = set()
    if not isinstance(plan, dict):
        return keys
    modifications = plan.get("modifications", [])
    if not isinstance(modifications, list):
        return keys

    for mod in modifications:
        if not isinstance(mod, dict):
            continue
        obj = str(mod.get("object_type", "")).upper().strip()
        fields = mod.get("fields", {})
        if not obj or not isinstance(fields, dict):
            continue
        for field in fields.keys():
            keys.add(f"{obj}.{str(field).upper().strip()}")
    return keys


def parse_plan_json(content: str) -> dict:
    """Parse the JSON object returned by the LLM without changing its payload."""
    return json.loads(content)


class PlanParser:
    def _parse_plan_json(self, content: str) -> dict:
        return parse_plan_json(content)

    def _format_reasoning_numbered(self, reasoning_text):
        """把长推理文本格式化为序号列表，便于阅读与排查。"""
        text = str(reasoning_text or "").strip()
        if not text:
            return "(无推理文本)"

        raw_parts = re.split(r"[\n\r]+|[。；;]", text)
        parts = []
        for part in raw_parts:
            p = str(part).strip()
            if not p:
                continue
            p = re.sub(r"^\d+[\.|、|\)]\s*", "", p)
            parts.append(p)

        if not parts:
            return text

        def _ensure_period(s):
            """若句末没有标点，补充句号。"""
            if s and s[-1] not in "。！？!?":
                return s + "。"
            return s

        return "\n".join([f"{idx}. {_ensure_period(item)}" for idx, item in enumerate(parts, start=1)])

    def _extract_plan_field_keys(self, plan):
        """提取计划中的对象.字段键集合，用于去重与提示增强。"""
        keys = set()
        if not isinstance(plan, dict):
            return keys

        for mod in plan.get("modifications", []):
            obj_type = str(mod.get("object_type", "")).upper().strip()
            fields = mod.get("fields", {})
            if not obj_type or not isinstance(fields, dict):
                continue
            for field_name in fields.keys():
                keys.add(f"{obj_type}.{str(field_name).upper().strip()}")

        return keys
