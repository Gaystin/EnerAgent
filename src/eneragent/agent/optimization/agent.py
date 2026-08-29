"""Optimization Agent: validate and apply an LLM plan to an IDF."""
from .modifier import IDFModifier
from .expressions import ExpressionEvaluator
from .rules.method_fields import MethodFieldRules
from .field_validator import FieldValidationRules
from .rules.conflicts import ConflictRules
from .rules.physical import PhysicalRules
from .rules.temperature import TemperatureRules
from .rules.keyword import build_field_keyword_rules
from .rules.hvac import HVACRules


class OptimizationAgent(
    IDFModifier,
    ExpressionEvaluator,
    MethodFieldRules,
    FieldValidationRules,
    ConflictRules,
    PhysicalRules,
    TemperatureRules,
    HVACRules,
):
    def initialize_optimization_agent(self) -> None:
        self.field_modification_history = {}
        self.field_locks = {}
        self.last_round_fields = set()
        self.field_keyword_rules = build_field_keyword_rules()
