from decimal import Decimal

import pytest

from app.trading.adapters import (
    BinanceOrderAdapter,
    OkxOrderAdapter,
    deterministic_client_order_id,
)
from app.trading.mock_adapter import MockOrderAdapter
from app.trading.models import (
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
)
from app.trading.service import OrderExecutionService


def make_request(**overrides) -> OrderRequest:
    values = {
        "exchange": "mock",
        "symbol": "BTCUSDT",
        "side": OrderSide.BUY,
        "order_type": OrderType.LIMIT,
        "quantity": Decimal("0.25"),
        "price": Decimal(50000),
        "idempotency_key": "strategy-signal-1",
    }
    values.update(overrides)
    return OrderRequest(**values)


def mock_service() -> tuple[OrderExecutionService, MockOrderAdapter]:
    adapter = MockOrderAdapter()
    return OrderExecutionService({"mock": adapter}), adapter


@pytest.mark.asyncio
async def test_submits_tracks_fill_and_publishes_events() -> None:
    service, adapter = mock_service()
    events = []
    service.subscribe(lambda event: events.append(event))
    adapter.set_outcome(deterministic_client_order_id(make_request()), "fill")

    order, submitted = await service.submit_order(make_request())

    assert submitted
    assert order.status == OrderStatus.FILLED
    assert order.filled_quantity == Decimal("0.25")
    assert [event.event_type for event in events] == [
        "submit_requested",
        "fill_recorded",
        "submit_accepted",
    ]
    assert len(service.audit_log(order.idempotency_key)) == 3


@pytest.mark.asyncio
async def test_duplicate_submit_does_not_send_second_order() -> None:
    service, _ = mock_service()
    request = make_request()

    first, first_submitted = await service.submit_order(request)
    second, second_submitted = await service.submit_order(request)

    assert first_submitted
    assert not second_submitted
    assert first.idempotency_key == second.idempotency_key
    submit_events = [event for event in service.audit_log() if event.event_type == "submit_requested"]
    assert len(submit_events) == 1
    assert any(event.event_type == "duplicate_submit_ignored" for event in service.audit_log())


@pytest.mark.asyncio
async def test_transient_submit_recovers_from_exchange_order() -> None:
    service, adapter = mock_service()
    adapter.set_outcome(deterministic_client_order_id(make_request()), "fail")

    order, submitted = await service.submit_order(make_request())

    assert submitted
    assert order.status == OrderStatus.NEW
    assert any(event.event_type == "submit_retry" for event in service.audit_log())


@pytest.mark.asyncio
async def test_cancel_and_failure_paths_are_audited() -> None:
    service, _ = mock_service()
    order, submitted = await service.submit_order(make_request())
    assert submitted and order.status == OrderStatus.NEW

    canceled = await service.cancel_order(order.idempotency_key)
    assert canceled and canceled.status == OrderStatus.CANCELED
    assert any(event.event_type == "cancel_requested" for event in service.audit_log())

    rejected, submitted = await service.submit_order(
        make_request(symbol="REJECTUSDT", idempotency_key="bad-order")
    )
    assert rejected.status == OrderStatus.FAILED
    assert not submitted
    assert any(event.event_type == "submit_failed" for event in service.audit_log(rejected.idempotency_key))


@pytest.mark.asyncio
async def test_reconciles_partial_fill_from_exchange() -> None:
    service, adapter = mock_service()
    request = make_request()
    order, submitted = await service.submit_order(request)
    assert submitted
    old = adapter.orders[order.client_order_id]
    adapter.orders[order.client_order_id] = old.__class__(
        exchange_order_id=old.exchange_order_id,
        client_order_id=old.client_order_id,
        status=OrderStatus.PARTIALLY_FILLED,
        filled_quantity=Decimal("0.125"),
        cumulative_quote=Decimal(6250),
        average_fill_price=Decimal(50000),
    )

    refreshed = await service.reconcile()

    assert order.status == OrderStatus.PARTIALLY_FILLED
    assert order.filled_quantity == Decimal("0.125")
    assert refreshed == [order]
    assert any(event.event_type == "reconciled" for event in service.audit_log())


class FakeSignedHttpClient:
    def __init__(self, response):
        self.response = response

    async def request_json(self, method, path, params=None, payload=None):
        return self.response


@pytest.mark.asyncio
async def test_binance_adapter_normalizes_exchange_snapshot() -> None:
    adapter = BinanceOrderAdapter(
        FakeSignedHttpClient(
            {
                "symbol": "BTCUSDT",
                "orderId": 123,
                "clientOrderId": "abc",
                "status": "PARTIALLY_FILLED",
                "executedQty": "0.10",
                "cummulativeQuoteQty": "5000",
                "fills": [{"price": "50000", "qty": "0.10", "time": 1738950000000}],
                "updateTime": 1738950000000,
            }
        )
    )
    snapshot = await adapter.submit_order(make_request(exchange="binance"))

    assert snapshot.exchange_order_id == "123"
    assert snapshot.status == OrderStatus.PARTIALLY_FILLED
    assert snapshot.filled_quantity == Decimal("0.10")
    assert len(snapshot.fills) == 1


@pytest.mark.asyncio
async def test_okx_adapter_normalizes_exchange_snapshot() -> None:
    adapter = OkxOrderAdapter(
        FakeSignedHttpClient(
            {
                "code": "0",
                "data": [
                    {
                        "ordId": "987",
                        "clOrdId": "abc",
                        "state": "partially_filled",
                        "accFillSz": "0.2",
                        "avgPx": "50000",
                    }
                ],
            }
        )
    )
    snapshot = await adapter.submit_order(make_request(exchange="okx", idempotency_key="okx-1"))

    assert snapshot.exchange_order_id == "987"
    assert snapshot.status == OrderStatus.PARTIALLY_FILLED
    assert snapshot.filled_quantity == Decimal("0.2")
    assert snapshot.average_fill_price == Decimal(50000)
    assert adapter._instrument("BTCUSDT") == "BTC-USDT"


@pytest.mark.asyncio
async def test_service_rejects_duplicate_client_order_ids_across_keys() -> None:
    service, _ = mock_service()
    request = make_request(client_order_id="same-client-id")

    await service.submit_order(request)
    duplicate = make_request(idempotency_key="different-key", client_order_id="same-client-id")
    order, submitted = await service.submit_order(duplicate)

    assert not submitted
    assert order.idempotency_key == "strategy-signal-1"


def test_service_reports_health() -> None:
    service, _ = mock_service()
    health = service.health()

    assert health["status"] == "ok"
    assert health["adapters"] == ["mock"]
