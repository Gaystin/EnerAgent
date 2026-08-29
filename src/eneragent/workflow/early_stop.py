from __future__ import annotations



class EarlyStopPolicy:
    def _should_early_stop_workflow(self, workflow_id):
        """判断单条工作流是否应提前停止（达到目标或节能幅度收敛）。"""
        if not self.early_stop_enabled:
            return False, ""

        with self.workflows_lock:
            wf = self.workflows.get(workflow_id, {})
            iteration_history = list(wf.get('iteration_history', []) or [])

        if len(iteration_history) < max(2, int(self.early_stop_min_iterations)):
            return False, ""

        baseline = iteration_history[0].get('metrics', {}) if iteration_history else {}
        latest = iteration_history[-1].get('metrics', {}) if iteration_history else {}

        try:
            baseline_total = float(baseline.get('total_site_energy_kwh', 0) or 0)
            latest_total = float(latest.get('total_site_energy_kwh', 0) or 0)
        except Exception:
            return False, ""

        if baseline_total <= 0:
            return False, ""

        latest_saving_pct = (baseline_total - latest_total) / baseline_total * 100.0
        if bool(getattr(self, 'early_stop_target_enabled', True)):
            if latest_saving_pct >= float(self.early_stop_target_total_saving_pct):
                return True, f"已达到目标节能率 {latest_saving_pct:.2f}% (阈值 {self.early_stop_target_total_saving_pct:.2f}%)"

        saving_series = []
        for item in iteration_history[1:]:
            m = item.get('metrics', {})
            try:
                curr_total = float(m.get('total_site_energy_kwh', 0) or 0)
            except Exception:
                continue
            saving_series.append((baseline_total - curr_total) / baseline_total * 100.0)

        if not bool(getattr(self, 'early_stop_convergence_enabled', True)):
            return False, ""

        patience = max(1, int(self.early_stop_convergence_patience))
        if len(saving_series) < patience + 1:
            return False, ""

        recent = saving_series[-(patience + 1):]
        deltas = [recent[i] - recent[i - 1] for i in range(1, len(recent))]
        abs_deltas = [abs(d) for d in deltas]
        threshold = float(self.early_stop_min_delta_pct)
        if abs_deltas and all(delta <= threshold for delta in abs_deltas):
            return True, f"节能幅度收敛：最近{patience}轮节能率绝对变化均≤{threshold:.2f}个百分点"

        return False, ""
