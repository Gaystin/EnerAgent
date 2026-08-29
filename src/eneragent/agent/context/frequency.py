from __future__ import annotations


class ContextFrequency:
    def _update_suggestion_frequency_for_workflow(self, workflow_id, plan):
        """统计每轮最终执行建议中的对象/字段出现频率（按工作流独立记录）。"""
        if not workflow_id or workflow_id not in self.workflows:
            return
        if not isinstance(plan, dict):
            return

        modifications = plan.get('modifications', []) or []
        if not isinstance(modifications, list) or not modifications:
            return

        with self.workflows_lock:
            wf = self.workflows.get(workflow_id)
            if not wf:
                return

            obj_freq = wf.get('suggestion_object_frequency')
            field_freq = wf.get('suggestion_field_frequency')
            obj_freq_by_iter = wf.get('suggestion_object_frequency_by_iteration')
            field_freq_by_iter = wf.get('suggestion_field_frequency_by_iteration')
            if not isinstance(obj_freq, dict):
                obj_freq = {}
            if not isinstance(field_freq, dict):
                field_freq = {}
            if not isinstance(obj_freq_by_iter, dict):
                obj_freq_by_iter = {}
            if not isinstance(field_freq_by_iter, dict):
                field_freq_by_iter = {}

            iteration_no = getattr(self._log_context, 'iteration', None)
            try:
                iteration_no = int(iteration_no) if iteration_no is not None else None
            except Exception:
                iteration_no = None

            if iteration_no is not None:
                iter_key = str(iteration_no)
                if iter_key not in obj_freq_by_iter or not isinstance(obj_freq_by_iter.get(iter_key), dict):
                    obj_freq_by_iter[iter_key] = {}
                if iter_key not in field_freq_by_iter or not isinstance(field_freq_by_iter.get(iter_key), dict):
                    field_freq_by_iter[iter_key] = {}

            for mod in modifications:
                if not isinstance(mod, dict):
                    continue
                obj_type = str(mod.get('object_type', '')).strip()
                if not obj_type:
                    continue
                obj_key = obj_type.upper()
                obj_freq[obj_key] = int(obj_freq.get(obj_key, 0)) + 1
                if iteration_no is not None:
                    iter_key = str(iteration_no)
                    obj_freq_by_iter[iter_key][obj_key] = int(obj_freq_by_iter[iter_key].get(obj_key, 0)) + 1

                fields = mod.get('fields', {})
                if not isinstance(fields, dict):
                    continue
                for field_name in fields.keys():
                    field_key = f"{obj_key}.{str(field_name).strip().upper()}"
                    field_freq[field_key] = int(field_freq.get(field_key, 0)) + 1
                    if iteration_no is not None:
                        iter_key = str(iteration_no)
                        field_freq_by_iter[iter_key][field_key] = int(field_freq_by_iter[iter_key].get(field_key, 0)) + 1

            wf['suggestion_object_frequency'] = obj_freq
            wf['suggestion_field_frequency'] = field_freq
            wf['suggestion_object_frequency_by_iteration'] = obj_freq_by_iter
            wf['suggestion_field_frequency_by_iteration'] = field_freq_by_iter

    def _get_field_usage_summary(self, max_high_freq=10, max_low_freq=10):
        """生成字段使用频率摘要，用于LLM prompt"""
        return self.knowledge_base.get_field_usage_summary(
            field_modification_history=getattr(self, "field_modification_history", {}) or {},
            max_high_freq=max_high_freq,
            max_low_freq=max_low_freq,
        )
