from __future__ import annotations

from typing import Dict, Optional


def contains_threshold_intent(text: str) -> bool:
    """判断文本是否包含阈值/上下限语义。"""
    text_lower = str(text or "").lower()
    threshold_keywords = [
        "阈值", "上下限", "上限", "下限", "限制", "最大", "最小",
        "threshold", "limit", "upper", "lower",
    ]
    return any(keyword in text_lower for keyword in threshold_keywords)


def get_temperature_mapping_issue(plan: Dict, user_request: str) -> Optional[str]:
    """校验温度建议是否符合“设计温度优先、阈值按语义启用”的规则。"""
    if not isinstance(plan, dict):
        return "计划格式无效"

    reasoning = str(plan.get("reasoning", ""))
    text_for_intent = f"{user_request}\n{reasoning}"
    has_threshold_intent = contains_threshold_intent(text_for_intent)

    has_ideal_threshold_fields = False
    has_sizing_design_fields = False

    for mod in plan.get("modifications", []):
        object_type = str(mod.get("object_type", "")).upper()
        fields = mod.get("fields", {})
        if not isinstance(fields, dict):
            continue

        field_names_upper = {str(field).upper() for field in fields.keys()}

        if object_type == "ZONEHVAC:IDEALLOADSAIRSYSTEM":
            if (
                "MINIMUM_COOLING_SUPPLY_AIR_TEMPERATURE" in field_names_upper
                or "MAXIMUM_HEATING_SUPPLY_AIR_TEMPERATURE" in field_names_upper
            ):
                has_ideal_threshold_fields = True

        if object_type == "SIZING:ZONE":
            if (
                "ZONE_COOLING_DESIGN_SUPPLY_AIR_TEMPERATURE" in field_names_upper
                or "ZONE_HEATING_DESIGN_SUPPLY_AIR_TEMPERATURE" in field_names_upper
            ):
                has_sizing_design_fields = True

    if not has_threshold_intent and has_ideal_threshold_fields and not has_sizing_design_fields:
        return "未检测到阈值语义，但方案使用了IdealLoads阈值字段且缺少Sizing:Zone设计温度字段"

    return None


class TemperatureRules:
    def _contains_threshold_intent(self, text):
        """判断文本是否包含阈值/上下限语义。"""
        return self.knowledge_base.contains_threshold_intent(text)

    def _get_temperature_mapping_issue(self, plan, user_request):
        """校验温度建议是否符合“设计温度优先、阈值按语义启用”的规则。"""
        return self.knowledge_base.get_temperature_mapping_issue(plan, user_request)
