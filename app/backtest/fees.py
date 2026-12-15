"""Deterministic fee and slippage models.

No randomness: the same price and size always produce the same fill, which is
what makes a backtest reproducible. ``seed`` on ``BacktestConfig`` is reserved
for future stochastic models and does not affect these implementations.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class FlatBpsFeeModel:
    """Charge a flat number of basis points on fill notional."""

    bps: float = 10.0

    def charge(self, notional: float) -> float:
        return notional * self.bps / 10_000.0


@dataclass(slots=True, frozen=True)
class FixedBpsSlippageModel:
    """Move the fill price adversely by a fixed number of basis points."""

    bps: float = 5.0

    def buy_price(self, price: float) -> float:
        return price * (1.0 + self.bps / 10_000.0)

    def sell_price(self, price: float) -> float:
        return price * (1.0 - self.bps / 10_000.0)
