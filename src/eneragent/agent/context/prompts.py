from __future__ import annotations

from typing import Dict, Set


def build_novelty_directive(
    last_round_fields: Set[str],
    field_modification_history: Dict[str, int],
    rejected_plan_keys: Set[str] = None,
    max_items: int = 10,
) -> str:
    """构建给LLM的字段分布信息提示（非硬约束）。"""
    lines = ["【字段分布信息（仅供参考，非硬约束）】"]

    last_round = sorted(list(last_round_fields or set()))
    if last_round:
        lines.append("1) 以下为上一轮已使用字段：")
        for key in last_round[:max_items]:
            lines.append(f"   - {key}")

    if field_modification_history:
        sorted_freq = sorted(field_modification_history.items(), key=lambda x: x[1], reverse=True)
        high_freq = [str(k).upper() for k, _ in sorted_freq[:max_items]]
        if high_freq:
            lines.append("2) 以下为历史高频字段（信息展示）：")
            for key in high_freq:
                lines.append(f"   - {key}")

    rejected_keys = sorted(list(rejected_plan_keys or set()))
    if rejected_keys:
        lines.append("3) 以下为当前被判定不合格方案涉及字段（信息展示）：")
        for key in rejected_keys[:max_items]:
            lines.append(f"   - {key}")

    lines.append("4) 请选择物理合理、可执行且收益更高的字段组合。")
    lines.append("5) 建议保持对象类型覆盖度，避免单一方向反复试探。")
    return "\n".join(lines)


def build_retry_anti_repeat_directive(
    last_round_fields: Set[str],
    rejected_plan_keys: Set[str] = None,
    max_items: int = 12,
) -> str:
    """构建重试信息提示（非硬约束）。"""
    lines = ["【重试信息提示（仅供参考，非硬约束）】"]

    previous_fields = sorted(list(last_round_fields or set()))
    if previous_fields:
        lines.append("1) 以下是上一轮已实际修改字段：")
        for key in previous_fields[:max_items]:
            lines.append(f"   - {key}")

    rejected_fields = sorted(list(rejected_plan_keys or set()))
    if rejected_fields:
        lines.append("2) 以下是刚刚被判失败的字段集合（信息展示）：")
        for key in rejected_fields[:max_items]:
            lines.append(f"   - {key}")

    lines.append("3) 请优先保证修改可执行、物理合理、且预期节能收益更高。")
    lines.append("4) reasoning 和 modifications 应保持一致。")
    return "\n".join(lines)


def get_field_usage_summary(
    field_modification_history: Dict[str, int],
    max_high_freq: int = 10,
    max_low_freq: int = 10,
) -> str:
    """生成字段使用频率摘要，用于LLM prompt。"""
    if not field_modification_history:
        return "暂无历史修改记录，这是首轮优化。"

    sorted_fields = sorted(
        field_modification_history.items(),
        key=lambda x: x[1],
        reverse=True,
    )

    high_freq_fields = sorted_fields[:max_high_freq]
    low_freq_fields = sorted_fields[-max_low_freq:] if len(sorted_fields) > max_low_freq else []

    summary = "【历史字段修改频率统计】\n"

    if high_freq_fields:
        summary += "⚠️ 高频修改字段（统计信息）：\n"
        for field, count in high_freq_fields:
            summary += f"  - {field}: 已使用 {count} 次\n"

    if low_freq_fields:
        summary += "\n✅ 低频修改字段（统计信息）：\n"
        for field, count in low_freq_fields:
            summary += f"  - {field}: 仅使用 {count} 次\n"

    object_types_count = {}
    for field_key in field_modification_history.keys():
        obj_type = field_key.split('.')[0]
        object_types_count[obj_type] = object_types_count.get(obj_type, 0) + 1

    summary += f"\n已修改的对象类型数: {len(object_types_count)}\n"
    summary += "对象类型覆盖情况：\n"
    for obj_type, count in sorted(object_types_count.items(), key=lambda x: x[1], reverse=True):
        summary += f"  - {obj_type}: {count} 个字段被修改过\n"

    return summary


class ContextPrompts:
    def _build_novelty_directive(self, rejected_plan=None, max_items=10):
        """构建给LLM的低频/未出现字段约束，减少重复提案。"""
        rejected_keys = self.knowledge_base.extract_plan_field_keys(rejected_plan) if rejected_plan else set()
        return self.knowledge_base.build_novelty_directive(
            last_round_fields=getattr(self, "last_round_fields", set()) or set(),
            field_modification_history=getattr(self, "field_modification_history", {}) or {},
            rejected_plan_keys=rejected_keys,
            max_items=max_items,
        )

    def _build_retry_anti_repeat_directive(self, rejected_plan=None, max_items=12):
        """构建重试时的反重复约束，明确禁止原样返回同一字段集合。"""
        rejected_keys = self.knowledge_base.extract_plan_field_keys(rejected_plan) if rejected_plan else set()
        return self.knowledge_base.build_retry_anti_repeat_directive(
            last_round_fields=getattr(self, "last_round_fields", set()) or set(),
            rejected_plan_keys=rejected_keys,
            max_items=max_items,
        )
