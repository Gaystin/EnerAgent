from __future__ import annotations




class ConflictRules:
    def _filter_conflicting_parameter_modifications(self, target_updates):
        """保留输入修改项，不再对字段组合做硬绑定过滤。

        说明：
        - 字段组合由 LLM 与候选字段动态决定，避免固定搭配导致建议重复。
        - 反优化方向由 `_enforce_no_reverse_energy_updates` 负责修正，不在此处做组合层面的硬约束。
        """
        if not target_updates:
            return target_updates

        return target_updates

    def _check_parameter_coherence(self, object_type, field_name, old_value, new_value, coefficient):
        """参数相关性检查（轻量模式）。

        当前不再对字段之间做硬绑定约束，保持 LLM 字段组合灵活性；
        反优化方向由后续统一物理约束函数修正。
        """
        return None
