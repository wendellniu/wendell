"""Pure indicator functions. No strategy or engine state lives here."""

from __future__ import annotations

from collections.abc import Sequence


def _check_period(period: int) -> None:
    if period <= 0:
        raise ValueError("period must be positive")


def sma(values: Sequence[float], period: int) -> float | None:
    """Simple moving average of the last ``period`` values."""
    _check_period(period)
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def ema(values: Sequence[float], period: int) -> float | None:
    """Exponential moving average seeded with the first ``period`` SMA."""
    _check_period(period)
    if len(values) < period:
        return None
    multiplier = 2.0 / (period + 1.0)
    result = sum(values[:period]) / period
    for value in values[period:]:
        result = value * multiplier + result * (1.0 - multiplier)
    return result


def rolling_mean(values: Sequence[float], period: int) -> float | None:
    return sma(values, period)


def rolling_std(values: Sequence[float], period: int) -> float | None:
    """Population standard deviation of the last ``period`` values."""
    _check_period(period)
    if len(values) < period:
        return None
    window = values[-period:]
    mean = sum(window) / period
    variance = sum((value - mean) ** 2 for value in window) / period
    return variance ** 0.5


def zscore(values: Sequence[float], period: int) -> float | None:
    """Z-score of the latest value against the trailing ``period`` window."""
    _check_period(period)
    if len(values) < period:
        return None
    mean = sum(values[-period:]) / period
    std = rolling_std(values, period)
    if not std:
        return None
    return (values[-1] - mean) / std
