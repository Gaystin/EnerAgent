from __future__ import annotations


class DecisionFallback:
    def _get_default_suggestions(self, iteration):
        """无法获得LLM建议时的默认优化方案"""
        defaults = {
            "clarification_needed": False,
            "reasoning": f"第{iteration}轮使用默认优化方案",
            "confidence": "low",
            "modifications": [
                {
                    "object_type": "Lights",
                    "name_filter": None,
                    "fields": {
                        "Watts_per_Floor_Area": "existing_value * coefficient"
                    }
                }
            ]
        }
        return defaults
