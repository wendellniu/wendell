"""Backtest adapter.

It feeds historical candles through the very same ``StrategyEngine.run`` path
used in live trading, so strategy code is never duplicated or forked.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from app.domain.models import Candle
from app.strategy.engine import StrategyEngine
from app.strategy.types import PositionState, Signal, StrategyInput


class BacktestStrategyAdapter:
    """Drive a managed strategy over a candle series and collect signals."""

    def __init__(self, engine: StrategyEngine, strategy_name: str) -> None:
        self.engine = engine
        self.strategy_name = strategy_name
        if strategy_name not in [item["name"] for item in engine.list_configs()]:
            self.engine.create(strategy_name)

    def run(
        self,
        candles: Sequence[Candle],
        symbol: str,
        *,
        warmup: int = 0,
        position_provider: Callable[[int, str], PositionState | None] | None = None,
    ) -> list[Signal]:
        """Return one standardized signal per bar (signals are never None here).

        ``position_provider`` lets a backtester feed simulated open positions
        into strategies that support exit decisions.
        """
        if self.engine.describe(self.strategy_name)["status"] != "running":
            self.engine.start(self.strategy_name)

        signals: list[Signal] = []
        for index in range(warmup, len(candles)):
            window = list(candles[: index + 1])
            current = position_provider(index, symbol) if position_provider else None
            signal = self.engine.run(
                self.strategy_name,
                StrategyInput(symbol=symbol, candles=window, current_position=current),
            )
            if signal is not None:
                signals.append(signal)
        return signals
