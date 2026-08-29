from __future__ import annotations

from typing import Dict, Optional, Set, Tuple


def check_field_diversity(
    plan: Dict,
    last_round_fields: Set[str],
    field_modification_history: Dict[str, int],
) -> Tuple[bool, Optional[str]]:
    """检查优化方案的字段多样性。"""
    if not isinstance(plan, dict) or 'modifications' not in plan:
        return True, None

    modifications = plan.get('modifications', [])
    if not modifications:
        return True, None

    current_fields = set()
    for mod in modifications:
        obj_type = str(mod.get('object_type', '')).upper()
        fields = mod.get('fields', {})
        for field_name in fields.keys():
            field_key = f"{obj_type}.{str(field_name).upper()}"
            current_fields.add(field_key)

    # 不再对“与上一轮重复率”设置硬限制。
    # 保留多样性检查入口，便于后续扩展其它丰富度规则。

    if field_modification_history:
        sorted_fields = sorted(
            field_modification_history.items(),
            key=lambda x: x[1],
            reverse=True,
        )
        top_5_high_freq = {field.upper() for field, _ in sorted_fields[:5]}

        overlap_count = 0
        for field in current_fields:
            if field.upper() in top_5_high_freq:
                overlap_count += 1

        if len(current_fields) > 0 and overlap_count / len(current_fields) >= 0.8:
            return True, None

    return True, None


class PlanValidator:
    def _force_plan_diversity(self, origin_plan, kb_context, target_min_categories=4, enforce_novelty=True):
        """强制执行多样性重排：当LLM纠偏仍失败时的兜底方案。

        策略：
        1. 收集原方案中已使用字段，标记为已占用
        2. 从知识库候选对象中补充“历史低频/未出现”的对象字段
        3. 尽可能将对象类别覆盖补齐到 target_min_categories
        4. 使用保守且物理合理的表达式（避免反优化）
        """
        if not isinstance(origin_plan, dict):
            return None

        try:
            used_fields = set()
            obj_field_count = {}

            for mod in origin_plan.get('modifications', []):
                obj_type = str(mod.get('object_type', '')).upper().strip()
                for field_name in mod.get('fields', {}).keys():
                    used_fields.add(f"{obj_type}.{str(field_name).upper().strip()}")
                    obj_field_count[obj_type] = obj_field_count.get(obj_type, 0) + 1

            origin_categories = set(obj_field_count.keys())
            origin_fields = self._extract_plan_field_keys(origin_plan)

            forced_plan = {
                "reasoning": origin_plan.get("reasoning", ""),
                "confidence": origin_plan.get("confidence", "medium"),
                "modifications": list(origin_plan.get("modifications", []))
            }

            candidates = []
            if isinstance(kb_context, dict):
                candidates = kb_context.get('candidates', []) or []

            last_round_fields = set(getattr(self, 'last_round_fields', set()) or set())

            # 收集可补充候选（仅数值且非特殊关键字）
            supplement_pool = []
            for cand in candidates:
                obj_type = str(cand.get('object_type', '')).upper().strip()
                if not obj_type:
                    continue
                for field_info in cand.get('field_semantics', []):
                    field_name = str(field_info.get('field_name', '')).strip()
                    if not field_name:
                        continue
                    current_val = cand.get('current_sample_values', {}).get(field_name, '')
                    if self._is_special_value(current_val) or (not self._is_numeric_value(current_val)):
                        continue

                    field_key = f"{obj_type}.{field_name.upper()}"
                    if field_key in used_fields:
                        continue

                    is_new_object = 0 if obj_type in origin_categories else 1
                    not_in_last_round = 1 if field_key not in last_round_fields else 0

                    # 按“优先补齐对象类别 + 本轮未用 + 稳定字典序”排序，不做低频/高频偏置
                    sort_key = (
                        -is_new_object,
                        -not_in_last_round,
                        obj_type,
                        field_name.upper()
                    )
                    supplement_pool.append((sort_key, obj_type, field_name, field_key))

            supplement_pool.sort(key=lambda x: x[0])

            target_new_categories = max(0, int(target_min_categories) - len(origin_categories))
            max_additions = max(2, min(10, target_new_categories + 4))

            # 仅根据覆盖度控制补充数量，不做“低频补充”要求
            if last_round_fields and origin_fields:
                max_additions = min(12, max(max_additions, 4))

            added_count = 0
            covered_categories = set(origin_categories)
            for _, target_type, field_name, field_key in supplement_pool:
                if added_count >= max_additions:
                    break

                expr = self._build_balanced_expression_for_field(target_type, field_name)
                forced_plan['modifications'].append({
                    "object_type": target_type,
                    "name_filter": None,
                    "apply_to_all": True,
                    "reasoning": f"补充{target_type}的{field_name}优化以提升多样性与覆盖度",
                    "fields": {field_name: expr}
                })
                used_fields.add(field_key)
                covered_categories.add(target_type)
                added_count += 1

                if len(covered_categories) >= int(target_min_categories) and added_count >= 2:
                    break

            if added_count == 0:
                # 这是可预期场景：候选可能已被用尽或均不可修改，不应视为错误告警
                total_candidates = len(candidates)
                self.logger.info(
                    f"自动多样性重排未补充新字段：候选对象数={total_candidates}，"
                    f"可能原因包括字段已使用、字段非数值或字段为特殊关键字（如autosize）"
                )
                return None

            if len(covered_categories) > len(origin_categories):
                self.logger.info(
                    f"自动多样性重排：补充了{added_count}项字段（覆盖度优先）；对象类别覆盖由{len(origin_categories)}提升到{len(covered_categories)}"
                )
                if len(origin_categories) == 0:
                    self.logger.info("说明：原方案缺少有效对象类别（通常是modifications为空或字段无效），重排后已补入可执行对象类别")
            else:
                self.logger.info(
                    f"自动多样性重排：补充了{added_count}项字段（覆盖度优先）；对象类别保持{len(covered_categories)}"
                )
            return self._deduplicate_plan_modifications(forced_plan, context_tag="自动多样性重排")

        except Exception as e:
            self.logger.error(f"自动多样性重排失败: {e}")
            return None

    def _count_plan_categories(self, plan):
        """统计计划中涉及的对象类别数量。"""
        if not isinstance(plan, dict):
            return 0

        categories = set()
        for mod in plan.get("modifications", []):
            object_type = str(mod.get("object_type", "")).strip()
            fields = mod.get("fields", {})
            if not object_type or not isinstance(fields, dict) or not fields:
                continue
            categories.add(object_type.upper())

        return len(categories)
