from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal


Side = Literal["long", "short"]
PositionStatus = Literal["open", "closed"]
SignalDirection = Literal["long", "short", "hold"]


@dataclass(slots=True, frozen=True)
class Candle:
    symbol: str
    interval: str
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    closed: bool = True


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
    side: Side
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
    side: Side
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
