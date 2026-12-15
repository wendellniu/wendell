from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import Any


class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    LIMIT = "limit"
    MARKET = "market"


class OrderStatus(str, Enum):
    PENDING_NEW = "pending_new"
    NEW = "new"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELED = "canceled"
    REJECTED = "rejected"
    FAILED = "failed"
    UNKNOWN = "unknown"


class TimeInForce(str, Enum):
    GTC = "gtc"
    IOC = "ioc"
    FOK = "fok"


TERMINAL_STATUSES = {OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED, OrderStatus.FAILED}


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class OrderRequest:
    exchange: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: Decimal
    idempotency_key: str
    price: Decimal | None = None
    time_in_force: TimeInForce = TimeInForce.GTC
    client_order_id: str | None = None
    created_at: datetime = field(default_factory=utc_now)

    def validate(self) -> None:
        if not self.exchange:
            raise ValueError("exchange is required")
        if not self.symbol:
            raise ValueError("symbol is required")
        if self.quantity <= 0:
            raise ValueError("quantity must be greater than zero")
        if self.order_type == OrderType.LIMIT and (self.price is None or self.price <= 0):
            raise ValueError("limit orders require a positive price")


@dataclass(frozen=True, slots=True)
class Fill:
    fill_id: str
    quantity: Decimal
    price: Decimal
    fee: Decimal = Decimal(0)
    filled_at: datetime = field(default_factory=utc_now)


@dataclass(slots=True)
class Order:
    exchange: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: Decimal
    idempotency_key: str
    client_order_id: str
    status: OrderStatus = OrderStatus.PENDING_NEW
    exchange_order_id: str | None = None
    price: Decimal | None = None
    time_in_force: TimeInForce = TimeInForce.GTC
    filled_quantity: Decimal = Decimal(0)
    cumulative_quote: Decimal = Decimal(0)
    average_fill_price: Decimal | None = None
    fills: list[Fill] = field(default_factory=list)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES


@dataclass(slots=True)
class OrderEvent:
    order_id: str
    client_order_id: str
    event_type: str
    status: OrderStatus
    reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utc_now)
    sequence: int = 0


@dataclass(frozen=True, slots=True)
class ExchangeSnapshot:
    exchange_order_id: str
    client_order_id: str
    status: OrderStatus
    filled_quantity: Decimal = Decimal(0)
    cumulative_quote: Decimal = Decimal(0)
    average_fill_price: Decimal | None = None
    fills: tuple[Fill, ...] = ()
    reason: str | None = None
    observed_at: datetime = field(default_factory=utc_now)


class ExchangeNetworkError(RuntimeError):
    """Retryable exchange transport failure."""


class ExchangeInvalidRequestError(RuntimeError):
    """Non-retryable exchange validation or rejection failure."""
