"""Standardized strategy contract types.

One signal format is shared by live trading and backtesting, so strategies are
never maintained in two variants.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Mapping, Sequence

from app.domain.models import Candle, SignalDirection

Side = Literal["long", "short", "flat"]
StrategyStatus = Literal["stopped", "running", "error"]
RunStatus = Literal["ok", "skipped_disabled", "error"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True, frozen=True)
class PositionState:
    """The current open position a strategy is allowed to reason about."""

    side: Side
    weight: float
    entry_price: float


@dataclass(slots=True, frozen=True)
class PositionSuggestion:
    """Target position proposed by a strategy (never an executable order)."""

    side: Side
    target_weight: float  # fraction of equity, 0.0 means flat
    leverage: float = 1.0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "side": self.side,
            "target_weight": self.target_weight,
            "leverage": self.leverage,
            "note": self.note,
        }


@dataclass(slots=True, frozen=True)
class StrategyInput:
    """Everything a strategy needs for one decision, independent of data source."""

    symbol: str
    candles: Sequence[Candle]
    params: Mapping[str, Any] = field(default_factory=dict)
    current_position: PositionState | None = None
    account_equity: float | None = None
    as_of: datetime = field(default_factory=utc_now)

    def closes(self) -> list[float]:
        return [float(c.close) for c in self.candles if c.closed]


@dataclass(slots=True, frozen=True)
class Signal:
    """Standardized strategy output consumed downstream by risk/orders/backtest."""

    symbol: str
    direction: SignalDirection
    strength: float  # 0.0 .. 1.0
    reason: str
    suggestion: PositionSuggestion
    strategy_name: str
    strategy_version: str
    generated_at: datetime = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "direction": self.direction,
            "strength": self.strength,
            "reason": self.reason,
            "suggestion": self.suggestion.to_dict(),
            "strategy_name": self.strategy_name,
            "strategy_version": self.strategy_version,
            "generated_at": self.generated_at.isoformat(),
            "metadata": dict(self.metadata),
        }


@dataclass(slots=True, frozen=True)
class StrategyConfig:
    """Runtime configuration for one managed strategy instance."""

    name: str
    enabled: bool = True
    params: dict[str, Any] = field(default_factory=dict)
    interval: str = "1m"
    symbols: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "params": dict(self.params),
            "interval": self.interval,
            "symbols": list(self.symbols),
        }


@dataclass(slots=True, frozen=True)
class StrategyRunEvent:
    """Auditable record of every strategy run attempt."""

    event_id: str
    strategy_name: str
    symbol: str
    status: RunStatus
    signal: Signal | None
    latency_ms: float
    at: datetime
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "strategy_name": self.strategy_name,
            "symbol": self.symbol,
            "status": self.status,
            "signal": self.signal.to_dict() if self.signal else None,
            "latency_ms": self.latency_ms,
            "at": self.at.isoformat(),
            "error": self.error,
        }
