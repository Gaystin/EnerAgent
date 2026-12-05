"""Helpers for creating isolated per-workflow state."""
from __future__ import annotations


def create_workflow_state(idf_path: str, logger) -> dict:
    return {
        "best_metrics": None,
        "best_iteration": 0,
        "iteration_history": [],
        "current_idf_path": idf_path,
        "field_modification_history": {},
        "field_effectiveness": {},
        "object_effectiveness": {},
        "last_round_fields": set(),
        "field_locks": {},
        "suggestion_object_frequency": {},
        "suggestion_field_frequency": {},
        "suggestion_object_frequency_by_iteration": {},
        "suggestion_field_frequency_by_iteration": {},
        "last_parameter_detail_lines": [],
        "last_parameter_updates": [],
        "workflow_total_duration_sec": 0.0,
        "llm_total_duration_sec": 0.0,
        "sim_total_duration_sec": 0.0,
        "llm_call_records": [],
        "sim_call_records": [],
        "llm_token_records": [],
        "logger": logger,
    }


class WorkflowStateManagement:
    def _record_workflow_timing(self, workflow_id, phase, duration_sec, call_label=None, extra=None):
        """记录工作流级耗时统计，确保并行场景下不串数据。"""
        if not workflow_id or workflow_id not in self.workflows:
            return

        duration_value = max(0.0, float(duration_sec or 0.0))
        with self.workflows_lock:
            wf = self.workflows.get(workflow_id)
            if not wf:
                return

            if phase == "llm":
                wf['llm_total_duration_sec'] = float(wf.get('llm_total_duration_sec', 0.0)) + duration_value
                wf.setdefault('llm_call_records', []).append({
                    'call_label': call_label or f"llm_call_{len(wf.get('llm_call_records', [])) + 1}",
                    'duration_sec': duration_value,
                    'extra': extra or {}
                })
            elif phase == "simulation":
                wf['sim_total_duration_sec'] = float(wf.get('sim_total_duration_sec', 0.0)) + duration_value
                wf.setdefault('sim_call_records', []).append({
                    'call_label': call_label or f"simulation_call_{len(wf.get('sim_call_records', [])) + 1}",
                    'duration_sec': duration_value,
                    'extra': extra or {}
                })

    def update_best_metrics(self, metrics, iteration):
        """更新最优指标"""
        if self.best_metrics is None:
            self.best_metrics = metrics
            self.best_iteration = iteration
            self.logger.info(f"【最优值】第{iteration}轮为新的最优方案")
        else:
            if metrics['total_site_energy_kwh'] < self.best_metrics['total_site_energy_kwh']:
                energy_saved = self.best_metrics['total_site_energy_kwh'] - metrics['total_site_energy_kwh']
                save_pct = (energy_saved / self.best_metrics['total_site_energy_kwh'] * 100)

                self.best_metrics = metrics
                self.best_iteration = iteration

                self.logger.info(f"【最优值更新】第{iteration}轮为新的最优方案！")
                self.logger.info(f"节能 {energy_saved:.2f} kWh ({save_pct:.1f}%)")
            else:
                energy_diff = metrics['total_site_energy_kwh'] - self.best_metrics['total_site_energy_kwh']
                self.logger.info(f"\n【对比最优值】本轮能耗增加 {energy_diff:.2f} kWh，未超过最优值")
