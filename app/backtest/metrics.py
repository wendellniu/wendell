"""Performance metrics and equity-curve construction.

Crypto markets run 24/7, so annualization uses calendar periods for each bar
interval rather than a 252-day equity convention. All ratios use a zero
risk-free rate.
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Sequence

from app.backtest.models import EquityPoint, PerformanceMetrics, TradeRecord, _r

# Bars per year for common crypto candle intervals (24/7 markets).
_PERIODS_PER_YEAR: dict[str, int] = {
    "1m": 525_600,
    "3m": 175_200,
    "5m": 105_120,
    "15m": 35_040,
    "30m": 17_520,
    "1h": 8_760,
    "2h": 4_380,
    "4h": 2_190,
    "6h": 1_460,
    "12h": 730,
    "1d": 365,
    "1w": 52,
}


def periods_per_year(interval: str) -> int:
    """Return annualization factor, defaulting to 1-minute bars."""
    return _PERIODS_PER_YEAR.get(interval.lower(), _PERIODS_PER_YEAR["1m"])


def build_equity_curve(
    timestamps: Sequence[str], equity_values: Sequence[float]
) -> tuple[list[EquityPoint], float]:
    """Mark each bar against the running peak and return the curve + max DD."""
    points: list[EquityPoint] = []
    peak = equity_values[0] if equity_values else 0.0
    max_drawdown = 0.0
    for timestamp, equity in zip(timestamps, equity_values):
        peak = max(peak, equity)
        drawdown = (peak - equity) / peak if peak > 0 else 0.0
        max_drawdown = max(max_drawdown, drawdown)
        points.append(EquityPoint(timestamp=timestamp, equity=_r(equity), drawdown=_r(drawdown)))
    return points, max_drawdown


def compute_metrics(
    initial_capital: float,
    equity_values: Sequence[float],
    trades: Sequence[TradeRecord],
    interval: str,
    max_drawdown: float,
) -> PerformanceMetrics:
    final_equity = equity_values[-1] if equity_values else initial_capital
    total_return = final_equity / initial_capital - 1.0 if initial_capital > 0 else 0.0

    bars = len(equity_values)
    ppy = periods_per_year(interval)
    if bars > 1 and total_return > -1:
        try:
            annualized_return = (1.0 + total_return) ** (ppy / (bars - 1)) - 1.0
        except OverflowError:
            annualized_return = float("inf")
        # Annualizing a very short run is not meaningful; clamp so the result
        # always stays finite and JSON-serializable.
        if not math.isfinite(annualized_return):
            annualized_return = 1e6
    else:
        annualized_return = 0.0

    period_returns = [
        equity_values[i] / equity_values[i - 1] - 1.0
        for i in range(1, bars)
        if equity_values[i - 1] > 0
    ]
    if period_returns:
        mean_return = statistics.fmean(period_returns)
        stdev = statistics.stdev(period_returns) if len(period_returns) > 1 else 0.0
        downside = math.sqrt(
            statistics.fmean(min(value, 0.0) ** 2 for value in period_returns)
        )
    else:
        mean_return = stdev = downside = 0.0

    sharpe = mean_return / stdev * math.sqrt(ppy) if stdev > 0 else 0.0
    sortino = mean_return / downside * math.sqrt(ppy) if downside > 0 else 0.0

    wins = [trade for trade in trades if trade.net_pnl > 0]
    losses = [trade for trade in trades if trade.net_pnl < 0]
    trade_count = len(trades)
    gross_win = sum(trade.net_pnl for trade in wins)
    gross_loss = abs(sum(trade.net_pnl for trade in losses))
    if gross_loss > 0:
        profit_factor = gross_win / gross_loss
    else:
        # No losing trades: report a large finite value rather than infinity so
        # the payload stays JSON-serializable and dashboard-friendly.
        profit_factor = 1e6 if gross_win > 0 else 0.0
    avg_trade_return = (
        statistics.fmean(trade.return_pct for trade in trades) if trades else 0.0
    )

    return PerformanceMetrics(
        initial_capital=_r(initial_capital, 2),
        final_equity=_r(final_equity, 2),
        total_return=_r(total_return, 6),
        annualized_return=_r(annualized_return, 6),
        max_drawdown=_r(max_drawdown, 6),
        sharpe_ratio=_r(sharpe, 6),
        sortino_ratio=_r(sortino, 6),
        win_rate=_r(len(wins) / trade_count if trade_count else 0.0, 6),
        trade_count=trade_count,
        winning_trades=len(wins),
        losing_trades=len(losses),
        profit_factor=_r(profit_factor, 6),
        avg_trade_return=_r(avg_trade_return, 6),
        bars=bars,
    )
