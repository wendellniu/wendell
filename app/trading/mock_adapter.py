from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from app.trading.models import (
    ExchangeNetworkError,
    ExchangeSnapshot,
    Fill,
    OrderRequest,
    OrderStatus,
)

Outcome = Literal["new", "partial", "fill", "reject", "fail", "cancel_reject"]


class MockOrderAdapter:
    """Deterministic adapter for execution tests and local paper workflows."""

    def __init__(self, exchange: str = "mock"):
        self.exchange = exchange
        self.outcomes: dict[str, Outcome] = {}
        self.orders: dict[str, ExchangeSnapshot] = {}
        self.submit_attempts: dict[str, int] = {}

    def set_outcome(self, client_order_id: str, outcome: Outcome) -> None:
        self.outcomes[client_order_id] = outcome

    async def submit_order(self, request: OrderRequest) -> ExchangeSnapshot:
        if request.client_order_id in self.orders:
            return self.orders[request.client_order_id]
        if request.symbol == "REJECTUSDT":
            raise RuntimeError("adapter rejection")
        outcome = self.outcomes.get(request.client_order_id or "", "new")
        if outcome == "reject":
            raise RuntimeError("adapter rejection")
        if outcome == "fail":
            attempt = self.submit_attempts.get(request.client_order_id, 0) + 1
            self.submit_attempts[request.client_order_id] = attempt
            if attempt == 1:
                raise ExchangeNetworkError("transient adapter failure")
        order_id = f"MOCK-{request.client_order_id[:12].upper()}"
        snapshot = self._snapshot(request, order_id, OrderStatus.NEW)
        if outcome == "partial":
            snapshot = self._snapshot(
                request,
                order_id,
                OrderStatus.PARTIALLY_FILLED,
                filled_quantity=request.quantity / 2,
                cumulative_quote=(request.quantity / 2) * (request.price or Decimal(100)),
            )
        elif outcome == "fill":
            snapshot = self._snapshot(
                request,
                order_id,
                OrderStatus.FILLED,
                filled_quantity=request.quantity,
                cumulative_quote=request.quantity * (request.price or Decimal(100)),
            )
        self.orders[request.client_order_id] = snapshot
        return snapshot

    async def cancel_order(
        self, symbol: str, exchange_order_id: str | None, client_order_id: str
    ) -> ExchangeSnapshot:
        order = self.orders[client_order_id]
        if self.outcomes.get(client_order_id) == "cancel_reject":
            raise RuntimeError("cancel rejected")
        canceled = ExchangeSnapshot(
            exchange_order_id=order.exchange_order_id,
            client_order_id=client_order_id,
            status=OrderStatus.CANCELED,
            filled_quantity=order.filled_quantity,
            cumulative_quote=order.cumulative_quote,
            average_fill_price=order.average_fill_price,
            fills=order.fills,
            observed_at=datetime.now(UTC),
        )
        self.orders[client_order_id] = canceled
        return canceled

    async def fetch_order(
        self, symbol: str, exchange_order_id: str | None, client_order_id: str
    ) -> ExchangeSnapshot | None:
        return self.orders.get(client_order_id)

    def _snapshot(
        self,
        request: OrderRequest,
        order_id: str,
        status: OrderStatus,
        filled_quantity: Decimal = Decimal(0),
        cumulative_quote: Decimal = Decimal(0),
        reason: str | None = None,
    ) -> ExchangeSnapshot:
        fill_price = request.price or Decimal(100)
        fills: tuple[Fill, ...] = ()
        if filled_quantity > 0:
            fills = (Fill(fill_id=f"{order_id}:1", quantity=filled_quantity, price=fill_price),)
        return ExchangeSnapshot(
            exchange_order_id=order_id,
            client_order_id=request.client_order_id,
            status=status,
            filled_quantity=filled_quantity,
            cumulative_quote=cumulative_quote,
            average_fill_price=fill_price if filled_quantity > 0 else None,
            fills=fills,
            reason=reason,
        )
