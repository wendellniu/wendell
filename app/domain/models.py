"""Normalized market data models shared by strategy, execution and backtest modules.

Every exchange adapter converts its proprietary payloads into these models, so
business code never depends on a specific exchange SDK. Values that represent
money or quantity use ``Decimal`` to avoid floating point drift.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Side = Literal["buy", "sell"]
SignalDirection = Literal["long", "short", "hold"]
MarketEventType = Literal["candle", "trade", "orderbook", "ticker"]


def _to_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Candle(BaseModel):
    """A single OHLCV candle, normalized across exchanges."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    interval: str
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    closed: bool = True

    _dec = field_validator("open", "high", "low", "close", "volume", mode="before")(_to_decimal)

    @property
    def open_time_ms(self) -> int:
        return int(self.open_time.timestamp() * 1000)


class Trade(BaseModel):
    """A public market trade (taker side)."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    trade_id: str
    price: Decimal
    quantity: Decimal
    side: Side
    timestamp: datetime

    _dec = field_validator("price", "quantity", mode="before")(_to_decimal)


class OrderBookLevel(BaseModel):
    price: Decimal
    quantity: Decimal

    _dec = field_validator("price", "quantity", mode="before")(_to_decimal)


class OrderBook(BaseModel):
    """A level-2 order book snapshot."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    bids: list[OrderBookLevel] = Field(default_factory=list)
    asks: list[OrderBookLevel] = Field(default_factory=list)
    last_update_id: int | None = None
    timestamp: datetime = Field(default_factory=_utcnow)


class Ticker(BaseModel):
    """24-hour rolling ticker snapshot."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    last_price: Decimal
    bid: Decimal | None = None
    ask: Decimal | None = None
    volume_24h: Decimal = Decimal("0")
    price_change_pct: Decimal = Decimal("0")
    timestamp: datetime = Field(default_factory=_utcnow)

    _dec = field_validator(
        "last_price", "bid", "ask", "volume_24h", "price_change_pct", mode="before"
    )(_to_decimal)


class MarketEvent(BaseModel):
    """A real-time event pushed from an exchange stream."""

    model_config = ConfigDict(frozen=True)

    type: MarketEventType
    symbol: str
    exchange: str
    payload: dict[str, Any]
    received_at: datetime = Field(default_factory=_utcnow)
