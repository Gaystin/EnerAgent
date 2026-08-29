from __future__ import annotations

from .effectiveness import ContextEffectiveness
from .frequency import ContextFrequency
from .history import ContextHistory, LLMIterationEfficiencyAgent
from .prompts import ContextPrompts


class ContextAgent(ContextHistory, ContextEffectiveness, ContextFrequency, ContextPrompts):
    def _check_field_diversity(self, plan):
        """检查优化方案的字段多样性。"""
        return self.knowledge_base.check_field_diversity(
            plan=plan,
            last_round_fields=getattr(self, "last_round_fields", set()) or set(),
            field_modification_history=getattr(self, "field_modification_history", {}) or {},
        )

    def initialize_context_agent(self) -> None:
        if self.optimization_mode == "convergence":
            self.early_stop_target_enabled = False
            self.early_stop_convergence_enabled = True
            self.iteration_efficiency_agent = None
        else:
            self.early_stop_target_enabled = True
            self.early_stop_convergence_enabled = False
            self.iteration_efficiency_agent = LLMIterationEfficiencyAgent(
                target_saving_pct=self.early_stop_target_total_saving_pct
            )

        self.total_tokens_used = 0
        self.llm_calls_count = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cached_input_tokens = 0
        self.current_user_request = ""
        self.current_plan_context = ""
