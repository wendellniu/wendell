from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from typing import Any

from app.trading.models import (
    ExchangeInvalidRequestError,
    ExchangeNetworkError,
    ExchangeSnapshot,
    Order,
    OrderEvent,
    OrderRequest,
    OrderStatus,
    utc_now,
)

ActiveOrderAdapter = Any
OrderListener = Callable[[OrderEvent], Awaitable[None]]


class OrderExecutionService:
    """Owns normalized orders, idempotency, retries, reconciliation, and audit events."""

    def __init__(self, adapters: Mapping[str, ActiveOrderAdapter], max_attempts: int = 3):
        self.adapters = dict(adapters)
        self.orders: dict[str, Order] = {}
        self.order_by_client_id: dict[str, str] = {}
        self.events: list[OrderEvent] = []
        self.listeners: list[OrderListener] = []
        self._lock = asyncio.Lock()
        self.max_attempts = max(1, max_attempts)

    def subscribe(self, listener: OrderListener) -> None:
        self.listeners.append(listener)

    async def submit_order(self, request: OrderRequest) -> tuple[Order, bool]:
        request.validate()
        async with self._lock:
            client_order_id = self._client_id(request)
            existing_id = self.order_by_client_id.get(client_order_id)
            if existing_id:
                order = self.orders[existing_id]
                self._audit(order, "duplicate_submit_ignored", order.status, "idempotency key already submitted")
                return order, False

            request = replace(request, client_order_id=client_order_id)
            order = self._create_order(request)
            self._audit(order, "submit_requested", order.status, details=self._request_details(request))
            attempts = 0
            while attempts < self.max_attempts:
                attempts += 1
                adapter = self._adapter(order.exchange)
                try:
                    snapshot = await adapter.submit_order(request)
                    self._apply(order, snapshot, "submit_accepted")
                    return order, True
                except ExchangeNetworkError as error:
                    if attempts >= self.max_attempts:
                        self._mark_failure(order, "submit_failed", str(error))
                        return order, False
                    self._audit(order, "submit_retry", order.status, str(error), {"attempt": attempts})
                    snapshot = await self._safe_fetch(adapter, order)
                    if snapshot is not None:
                        self._apply(order, snapshot, "submit_recovered")
                        return order, True
                except ExchangeInvalidRequestError as error:
                    order.status = OrderStatus.REJECTED
                    self._audit(order, "submit_rejected", order.status, str(error))
                    return order, False
                except Exception as error:
                    self._mark_failure(order, "submit_failed", str(error))
                    return order, False
            return order, False

    async def cancel_order(self, idempotency_key: str) -> Order | None:
        async with self._lock:
            order = self.orders.get(idempotency_key)
            if order is None:
                return None
            if order.is_terminal:
                self._audit(order, "cancel_ignored", order.status, "order already terminal")
                return order

            self._audit(order, "cancel_requested", order.status)
            adapter = self._adapter(order.exchange)
            try:
                snapshot = await adapter.cancel_order(order.symbol, order.exchange_order_id, order.client_order_id)
                self._apply(order, snapshot, "cancel_accepted")
            except ExchangeNetworkError as error:
                self._audit(order, "cancel_retry_needed", order.status, str(error))
                snapshot = await self._safe_fetch(adapter, order)
                if snapshot is None:
                    order.status = OrderStatus.FAILED
                    self._audit(order, "cancel_failed", order.status, str(error))
                else:
                    self._apply(order, snapshot, "cancel_recovered")
            except Exception as error:
                self._audit(order, "cancel_rejected", order.status, str(error))
            return order

    async def refresh_order(self, order: Order) -> Order:
        async with self._lock:
            adapter = self._adapter(order.exchange)
            snapshot = await self._safe_fetch(adapter, order)
            if snapshot is None:
                self._audit(order, "reconciliation_missing", order.status, "exchange order not found")
            else:
                self._apply(order, snapshot, "status_synced")
            return order

    async def reconcile(self) -> list[Order]:
        refreshed: list[Order] = []
        async with self._lock:
            for order in list(self.orders.values()):
                if order.is_terminal:
                    continue
                adapter = self._adapter(order.exchange)
                try:
                    snapshot = await adapter.fetch_order(order.symbol, order.exchange_order_id, order.client_order_id)
                except ExchangeNetworkError as error:
                    self._audit(order, "reconciliation_failed", order.status, str(error))
                    continue
                if snapshot is None:
                    self._audit(order, "reconciliation_missing", order.status, "exchange order not found")
                    continue
                if snapshot.status != order.status or snapshot.filled_quantity != order.filled_quantity:
                    self._apply(order, snapshot, "reconciled")
                refreshed.append(order)
        return refreshed

    def audit_log(self, order_id: str | None = None) -> list[OrderEvent]:
        if order_id is None:
            return list(self.events)
        return [event for event in self.events if event.order_id == order_id]

    def _adapter(self, exchange: str) -> ActiveOrderAdapter:
        if exchange not in self.adapters:
            raise ValueError(f"no adapter registered for {exchange}")
        return self.adapters[exchange]

    def _client_id(self, request: OrderRequest) -> str:
        if request.client_order_id:
            return request.client_order_id
        return hashlib.sha256(request.idempotency_key.encode("utf-8")).hexdigest()[:32]

    def _key_client_id(self, idempotency_key: str) -> str:
        return hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:32]

    def health(self) -> dict[str, Any]:
        active = sum(not order.is_terminal for order in self.orders.values())
        return {
            "status": "ok",
            "adapters": sorted(self.adapters),
            "orders": len(self.orders),
            "active_orders": active,
            "audit_events": len(self.events),
        }

    def _create_order(self, request: OrderRequest) -> Order:
        client_order_id = self._client_id(request)
        order = Order(
            exchange=request.exchange,
            symbol=request.symbol,
            side=request.side,
            order_type=request.order_type,
            quantity=request.quantity,
            idempotency_key=request.idempotency_key,
            client_order_id=client_order_id,
            price=request.price,
            time_in_force=request.time_in_force,
        )
        self.orders[order.idempotency_key] = order
        self.order_by_client_id[client_order_id] = order.idempotency_key
        return order

    def _safe_fetch(self, adapter: ActiveOrderAdapter, order: Order) -> ExchangeSnapshot | None:
        try:
            return _run_fetch(adapter, order)
        except Exception as error:
            self._audit(order, "fetch_failed", order.status, str(error))
            return None

    def _apply(self, order: Order, snapshot: ExchangeSnapshot, event_type: str) -> None:
        previous_status = order.status
        order.status = snapshot.status
        order.exchange_order_id = snapshot.exchange_order_id or order.exchange_order_id
        order.filled_quantity = snapshot.filled_quantity
        order.cumulative_quote = snapshot.cumulative_quote
        order.average_fill_price = snapshot.average_fill_price or order.average_fill_price
        if snapshot.fills:
            order.fills = list(snapshot.fills)
        order.updated_at = snapshot.observed_at or utc_now()
        if order.filled_quantity > 0 and previous_status != OrderStatus.PARTIALLY_FILLED:
            self._audit(order, "fill_recorded", order.status, details={"filled_quantity": str(order.filled_quantity)})
        if previous_status != order.status:
            self._audit(order, event_type, order.status, snapshot.reason, self._request_details(order))
        else:
            self._audit(order, event_type, order.status, snapshot.reason)

    def _mark_failure(self, order: Order, event_type: str, reason: str) -> None:
        order.status = OrderStatus.FAILED
        self._audit(order, event_type, order.status, reason)

    def _audit(
        self,
        order: Order,
        event_type: str,
        status: OrderStatus,
        reason: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        event = OrderEvent(
            order_id=order.idempotency_key,
            client_order_id=order.client_order_id,
            event_type=event_type,
            status=status,
            reason=reason,
            details=details or {},
            created_at=utc_now(),
            sequence=len(self.events) + 1,
        )
        self.events.append(event)
        self._notify(event)

    def _notify(self, event: OrderEvent) -> None:
        for listener in self.listeners:
            _schedule_listener(listener, event)

    def _request_details(self, value: OrderRequest | Order) -> dict[str, Any]:
        return {
            "exchange": value.exchange,
            "symbol": value.symbol,
            "side": value.side.value,
            "type": value.order_type.value,
            "quantity": str(value.quantity),
            "price": None if value.price is None else str(value.price),
            "time_in_force": value.time_in_force.value,
        }


async def _run_fetch(adapter: ActiveOrderAdapter, order: Order) -> ExchangeSnapshot | None:
    return await adapter.fetch_order(order.symbol, order.exchange_order_id, order.client_order_id)


def _schedule_listener(listener: OrderListener, event: OrderEvent) -> None:
    result = listener(event)
    if isinstance(result, Awaitable):
        asyncio.ensure_future(_consume_listener(result))


async def _consume_listener(result: Awaitable[None]) -> None:
    try:
        await result
    except Exception:
        return
