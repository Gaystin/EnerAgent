"""Domain-specific EnerAgent exceptions."""


class EnerAgentError(RuntimeError):
    """Base exception for workflow failures."""


class SimulationError(EnerAgentError):
    """EnergyPlus execution or output failure."""


class DecisionError(EnerAgentError):
    """LLM decision generation or parsing failure."""


class OptimizationError(EnerAgentError):
    """IDF validation or modification failure."""
