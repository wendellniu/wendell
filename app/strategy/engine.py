"""Strategy engine: registry, lifecycle, management and auditable run events."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any, Mapping

from app.strategy import strategies as _builtin_strategies  # noqa: F401  (auto-register)
from app.strategy.base import Strategy, register_strategy, strategy_registry
from app.strategy.types import (
    RunStatus,
    Signal,
    StrategyConfig,
    StrategyInput,
    StrategyRunEvent,
    StrategyStatus,
    utc_now,
)


@dataclass(slots=True)
class ManagedStrategy:
    instance: Strategy
    config: StrategyConfig
    status: StrategyStatus = "stopped"
    last_signal: Signal | None = None


class StrategyEngine:
    """Owns strategy instances and is the only place lifecycle is coordinated.

    New strategies join through ``register_strategy`` / ``register``; no engine
    code changes are needed to add one.
    """

    def __init__(self, max_events: int = 500) -> None:
        self._managed: dict[str, ManagedStrategy] = {}
        self._events: list[StrategyRunEvent] = []
        self._max_events = max_events

    # ---- catalogue -------------------------------------------------------
    def register(self, strategy_cls: type[Strategy]) -> None:
        register_strategy(strategy_cls)

    def available_strategies(self) -> list[dict[str, Any]]:
        return [
            {
                "name": cls.name,
                "version": cls.version,
                "description": cls.description,
                "default_params": cls.default_params(),
            }
            for cls in strategy_registry().values()
        ]

    # ---- instances & management ------------------------------------------
    def create(self, name: str, config: StrategyConfig | None = None) -> ManagedStrategy:
        cls = strategy_registry().get(name)
        if cls is None:
            raise KeyError(f"unknown strategy: {name}")
        cfg = config or StrategyConfig(name=name)
        if cfg.name != name:
            raise ValueError("config.name must match the strategy name")
        instance = cls()
        instance.configure(cfg.params)
        managed = ManagedStrategy(instance=instance, config=cfg)
        self._managed[name] = managed
        return managed

    def _require(self, name: str) -> ManagedStrategy:
        managed = self._managed.get(name)
        if managed is None:
            raise KeyError(f"strategy not created: {name}")
        return managed

    def start(self, name: str) -> ManagedStrategy:
        managed = self._require(name)
        managed.instance.on_start()
        managed.status = "running"
        return managed

    def stop(self, name: str) -> ManagedStrategy:
        managed = self._require(name)
        managed.instance.on_stop()
        managed.status = "stopped"
        return managed

    def enable(self, name: str, enabled: bool) -> StrategyConfig:
        managed = self._require(name)
        managed.config = StrategyConfig(**{**managed.config.to_dict(), "enabled": enabled})
        return managed.config

    def update_params(self, name: str, params: Mapping[str, Any]) -> StrategyConfig:
        managed = self._require(name)
        merged = {**managed.config.params, **dict(params)}
        managed.config = StrategyConfig(**{**managed.config.to_dict(), "params": merged})
        managed.instance.configure(merged)
        return managed.config

    def get_config(self, name: str) -> dict[str, Any]:
        return self._require(name).config.to_dict()

    def list_configs(self) -> list[dict[str, Any]]:
        return [item.config.to_dict() for item in self._managed.values()]

    def describe(self, name: str) -> dict[str, Any]:
        managed = self._require(name)
        return {
            **managed.instance.describe(),
            "status": managed.status,
            "enabled": managed.config.enabled,
        }

    # ---- execution -------------------------------------------------------
    def run(self, name: str, strategy_input: StrategyInput) -> Signal | None:
        """Run one decision and always record an auditable run event."""
        managed = self._require(name)
        started = time.perf_counter()
        signal: Signal | None = None
        status: RunStatus = "ok"
        error: str | None = None

        if not managed.config.enabled or managed.status == "stopped":
            status = "skipped_disabled"
        elif managed.status == "error":
            status = "error"
            error = "strategy is in error state"
        else:
            try:
                signal = managed.instance.compute_signal(strategy_input)
                managed.last_signal = signal
            except Exception as exc:  # keep the engine usable; surface via event
                status = "error"
                error = repr(exc)
                managed.status = "error"

        self._record(
            StrategyRunEvent(
                event_id=uuid.uuid4().hex,
                strategy_name=name,
                symbol=strategy_input.symbol,
                status=status,
                signal=signal,
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                at=utc_now(),
                error=error,
            )
        )
        return signal

    def _record(self, event: StrategyRunEvent) -> None:
        self._events.append(event)
        if len(self._events) > self._max_events:
            del self._events[: len(self._events) - self._max_events]

    def events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Newest-first run events for audit / dashboard consumption."""
        return [event.to_dict() for event in reversed(self._events[-limit:])]

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "registered_strategies": len(strategy_registry()),
            "created_instances": len(self._managed),
            "running_instances": sum(
                1 for item in self._managed.values() if item.status == "running"
            ),
            "events_recorded": len(self._events),
        }
