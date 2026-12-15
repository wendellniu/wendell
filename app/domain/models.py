"""Normalized market data models shared by strategy, execution and backtest modules.

Every exchange adapter converts its proprietary payloads into these models, so
business code never depends on a specific exchange SDK. Values that represent
money or quantity use ``Decimal`` to avoid floating point drift.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Side = Literal["buy", "sell"]
PositionSide = Literal["long", "short"]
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


@dataclass(slots=True, frozen=True)
class DerivativesSnapshot:
    symbol: str
    funding_rate: Decimal
    open_interest: Decimal
    long_short_ratio: Decimal
    basis: Decimal
    observed_at: datetime


@dataclass(slots=True, frozen=True)
class NewsItem:
    title: str
    published_at: datetime
    source: str
    is_announcement: bool = False


@dataclass(slots=True)
class Factor:
    name: str
    score: float
    weight: float
    reason: str


@dataclass(slots=True)
class ProfessionalSignal:
    symbol: str
    direction: SignalDirection
    score: float
    confidence: float
    recommended_amount: Decimal
    reasons: list[str]
    factors: list[Factor]
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    decision_latency_ms: float = 0.0


@dataclass(slots=True)
class RiskEvent:
    request_id: str
    action: str
    symbol: str
    accepted: bool
    reason: str | None
    latency_ms: float
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True, frozen=True)
class RiskRuleConfig:
    max_open_positions: int = 2
    max_notional: Decimal = Decimal("50")
    max_total_exposure: Decimal = Decimal("150")
    max_position_concentration: Decimal = Decimal("0.25")
    max_drawdown: Decimal = Decimal("0.05")
    stop_loss: Decimal = Decimal("0.015")
    profit_target: Decimal = Decimal("0.02")
    min_confidence: float = 0.6
    max_leverage: Decimal = Decimal("20")
    market_data_max_age_seconds: int = 180
    blacklisted_symbols: frozenset[str] = frozenset({"BADUSDT"})
    kill_switch: bool = False


@dataclass(slots=True)
class RiskConfigEvent:
    request_id: str
    actor: str
    changed_fields: dict[str, object]
    accepted: bool
    reason: str | None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class RiskPositionAction:
    position_id: str
    symbol: str
    action: Literal["close"]
    reason: str
    return_pct: Decimal


@dataclass(slots=True)
class RiskStatus:
    config: RiskRuleConfig
    equity: Decimal
    total_exposure: Decimal
    drawdown: Decimal
    position_actions: list[RiskPositionAction]


@dataclass(slots=True)
class PaperPosition:
    position_id: str
    symbol: str
    side: PositionSide
    entry_price: Decimal
    quantity: Decimal
    notional: Decimal
    leverage: Decimal
    margin_used: Decimal
    opened_at: datetime
    status: PositionStatus = "open"
    realized_pnl: Decimal = Decimal("0")
    fees_paid: Decimal = Decimal("0")
    slippage_cost: Decimal = Decimal("0")
    last_price: Decimal = Decimal("0")


@dataclass(slots=True)
class TradeRecord:
    position_id: str
    symbol: str
    side: PositionSide
    entry_price: Decimal
    exit_price: Decimal
    quantity: Decimal
    notional: Decimal
    gross_pnl: Decimal
    fee: Decimal
    slippage_cost: Decimal
    net_pnl: Decimal
    closed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class AccountSummary:
    balance: Decimal
    used_margin: Decimal
    unrealized_pnl: Decimal
    realized_pnl: Decimal
    total_return_rate: Decimal
    open_positions: int
    initial_balance: Decimal


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
