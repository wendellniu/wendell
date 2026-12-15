"""The single strategy interface plus a self-registering strategy catalogue.

Adding a new strategy only requires subclassing ``Strategy`` and decorating it
with ``@register_strategy`` -- the engine itself is never modified.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Mapping

from app.strategy.types import Signal, StrategyInput

_REGISTRY: dict[str, type[Strategy]] = {}


def register_strategy(strategy_cls: type[Strategy]) -> type[Strategy]:
    name = strategy_cls.name
    if not name:
        raise ValueError("strategy class must declare a non-empty name")
    existing = _REGISTRY.get(name)
    if existing is not None and existing is not strategy_cls:
        raise ValueError(f"duplicate strategy name: {name}")
    _REGISTRY[name] = strategy_cls
    return strategy_cls


def strategy_registry() -> dict[str, type[Strategy]]:
    """Return a copy so callers cannot mutate the catalogue directly."""
    return dict(_REGISTRY)


class Strategy(ABC):
    name: ClassVar[str] = ""
    version: ClassVar[str] = "1.0.0"
    description: ClassVar[str] = ""

    def __init__(self) -> None:
        # A freshly instantiated strategy is immediately usable with defaults.
        self.configure()

    @classmethod
    def default_params(cls) -> dict[str, Any]:
        return {}

    def configure(self, params: Mapping[str, Any] | None = None) -> None:
        merged = dict(self.default_params())
        if params:
            merged.update(dict(params))
        self.validate(merged)
        self._params = merged

    def validate(self, params: dict[str, Any]) -> None:
        """Hook for subclasses to reject invalid parameter combinations."""

    @property
    def params(self) -> dict[str, Any]:
        return dict(self._params)

    def effective_params(self, overrides: Mapping[str, Any] | None) -> dict[str, Any]:
        """Config params with optional per-run overrides (does not mutate state)."""
        merged = self.params
        if overrides:
            merged.update(dict(overrides))
        return merged

    def on_start(self) -> None:
        """Lifecycle hook called when the engine starts this strategy."""

    def on_stop(self) -> None:
        """Lifecycle hook called when the engine stops this strategy."""

    @abstractmethod
    def compute_signal(self, strategy_input: StrategyInput) -> Signal:
        """Pure decision function over one ``StrategyInput``."""

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "default_params": self.default_params(),
            "params": self.params,
        }
