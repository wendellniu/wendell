"""Reusable strategy engine.

Import from the concrete submodules (``engine``, ``strategies``, ``types`` ...)
to keep the package free of import cycles.
"""

from __future__ import annotations

from app.strategy.base import Strategy, register_strategy, strategy_registry
from app.strategy.types import (
    PositionState,
    PositionSuggestion,
    Signal,
    StrategyConfig,
    StrategyInput,
    StrategyRunEvent,
)

__all__ = [
    "Strategy",
    "register_strategy",
    "strategy_registry",
    "PositionState",
    "PositionSuggestion",
    "Signal",
    "StrategyConfig",
    "StrategyInput",
    "StrategyRunEvent",
]
