"""Simulated order matching and the in-memory position used by the backtester.

Decisions are taken from a completed bar and executed at the *next* bar, so a
signal can never use information from the bar it is filled on (no look-ahead).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.backtest.fees import FlatBpsFeeModel, FixedBpsSlippageModel
from app.backtest.models import FillMode, StrategySide

OrderAction = Literal["buy", "sell"]


@dataclass(slots=True)
class SimulatedPosition:
    """A single open simulated position. ``quantity`` is always non-negative."""

    side: StrategySide = "flat"
    quantity: float = 0.0
    entry_price: float = 0.0
    entry_fee: float = 0.0
    entry_time: str = ""


@dataclass(slots=True, frozen=True)
class Bar:
    """The OHLC prices a fill is evaluated against."""

    open: float
    high: float
    low: float
    close: float


@dataclass(slots=True, frozen=True)
class Fill:
    action: OrderAction
    price: float
    quantity: float
    fee: float
    notional: float


class MatchingEngine:
    """Turns a desired order into a deterministic fill at the next bar."""

    def __init__(
        self,
        fee_model: FlatBpsFeeModel | None = None,
        slippage_model: FixedBpsSlippageModel | None = None,
        fill_mode: FillMode = "market",
        limit_offset_bps: float = 5.0,
    ) -> None:
        self.fee_model = fee_model or FlatBpsFeeModel()
        self.slippage_model = slippage_model or FixedBpsSlippageModel()
        self.fill_mode: FillMode = fill_mode
        self.limit_offset_bps = limit_offset_bps

    def fill(
        self, action: OrderAction, signal_price: float, bar: Bar, quantity: float
    ) -> Fill | None:
        if quantity <= 0:
            return None

        if self.fill_mode == "market":
            base_price = bar.open
        else:
            base_price = self._limit_price(action, signal_price, bar)
            if base_price is None:
                return None

        price = (
            self.slippage_model.buy_price(base_price)
            if action == "buy"
            else self.slippage_model.sell_price(base_price)
        )
        notional = price * quantity
        return Fill(
            action=action,
            price=price,
            quantity=quantity,
            fee=self.fee_model.charge(notional),
            notional=notional,
        )

    def _limit_price(self, action: OrderAction, signal_price: float, bar: Bar) -> float | None:
        offset = self.limit_offset_bps / 10_000.0
        if action == "buy":
            limit = signal_price * (1.0 + offset)
            if bar.low > limit:          # never traded through our limit
                return None
            return min(limit, bar.open)  # better price if we gapped below it
        limit = signal_price * (1.0 - offset)
        if bar.high < limit:
            return None
        return max(limit, bar.open)
