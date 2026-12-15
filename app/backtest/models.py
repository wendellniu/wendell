"""Serializable data contracts for the backtest module.

All outputs use plain ``float`` values rounded to a stable precision so a run
is byte-for-byte reproducible from the same config and candle series. Price and
quantity inputs remain the normalized ``Decimal`` candles of the shared domain
contract; conversion to float happens once at the simulation boundary.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

StrategySide = Literal["long", "short", "flat"]
FillMode = Literal["market", "limit"]


def _r(value: float, digits: int = 8) -> float:
    return round(float(value), digits)


@dataclass(slots=True, frozen=True)
class BacktestConfig:
    """Deterministic inputs of a single backtest run."""

    strategy_name: str
    symbol: str
    interval: str = "1m"
    initial_capital: float = 10_000.0
    fee_bps: float = 10.0          # per-side taker fee, basis points of notional
    slippage_bps: float = 5.0      # adverse price move per fill, basis points
    fill_mode: FillMode = "market"
    limit_offset_bps: float = 5.0  # passive limit offset from signal price
    warmup_bars: int = 0           # bars used only to warm up indicators
    max_weight: float = 1.0        # hard cap on target position weight
    allow_short: bool = True       # backtest-level short switch
    strategy_params: dict[str, Any] = field(default_factory=dict)
    seed: int = 42                 # reserved for future stochastic models

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True, frozen=True)
class TradeRecord:
    """One closed round-trip (entry -> exit), with fees already netted."""

    symbol: str
    side: StrategySide
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    quantity: float
    gross_pnl: float
    fee: float
    net_pnl: float
    return_pct: float
    exit_reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True, frozen=True)
class EquityPoint:
    """Marked-to-market equity at a single bar close."""

    timestamp: str
    equity: float
    drawdown: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True, frozen=True)
class PerformanceMetrics:
    """Uniform performance summary shared by API, dashboard and comparison."""

    initial_capital: float
    final_equity: float
    total_return: float
    annualized_return: float
    max_drawdown: float
    sharpe_ratio: float
    sortino_ratio: float
    win_rate: float
    trade_count: int
    winning_trades: int
    losing_trades: int
    profit_factor: float
    avg_trade_return: float
    bars: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True, frozen=True)
class BacktestResult:
    """Complete, reproducible output of one backtest run."""

    run_id: str
    config: dict[str, Any]
    metrics: PerformanceMetrics
    equity_curve: list[EquityPoint]
    trades: list[TradeRecord]
    signal_count: int
    as_of: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "config": dict(self.config),
            "metrics": self.metrics.to_dict(),
            "equity_curve": [point.to_dict() for point in self.equity_curve],
            "trades": [trade.to_dict() for trade in self.trades],
            "signal_count": self.signal_count,
            "as_of": self.as_of,
        }
