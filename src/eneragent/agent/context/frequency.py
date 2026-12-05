from __future__ import annotations


class ContextFrequency:
    def _update_suggestion_frequency_for_workflow(self, workflow_id, iteration, updates):
        """Count each accepted object type and field once per round."""
        if not updates:
            return

        object_types = {update["type"].upper() for update in updates}
        fields = {f"{update['type'].upper()}.{update['field'].upper()}" for update in updates}
        with self.workflows_lock:
            workflow = self.workflows[workflow_id]
            for prefix, names in (("object", object_types), ("field", fields)):
                totals = workflow[f"suggestion_{prefix}_frequency"]
                workflow[f"suggestion_{prefix}_frequency_by_iteration"][str(iteration)] = dict.fromkeys(
                    sorted(names), 1
                )
                for name in names:
                    totals[name] = totals.get(name, 0) + 1

    def _get_field_usage_summary(self, max_high_freq=10, max_low_freq=10):
        """生成字段使用频率摘要，用于LLM prompt"""
        return self.knowledge_base.get_field_usage_summary(
            field_modification_history=getattr(self, "field_modification_history", {}) or {},
            max_high_freq=max_high_freq,
            max_low_freq=max_low_freq,
        )
