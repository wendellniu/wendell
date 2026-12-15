"""Historical backtesting for strategies built on the shared strategy interface.

The engine never re-implements strategy logic: it drives ``StrategyEngine.run``
(the exact path live trading uses) with historical candles and simulates fills,
fees and slippage. Import concrete classes from the submodules to avoid cycles.
"""

from __future__ import annotations

from app.backtest.engine import BacktestEngine
from app.backtest.models import (
    BacktestConfig,
    BacktestResult,
    EquityPoint,
    PerformanceMetrics,
    TradeRecord,
)

__all__ = [
    "BacktestEngine",
    "BacktestConfig",
    "BacktestResult",
    "EquityPoint",
    "PerformanceMetrics",
    "TradeRecord",
]
