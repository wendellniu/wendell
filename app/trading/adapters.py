from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, ClassVar, Protocol, runtime_checkable

from app.trading.models import (
    ExchangeInvalidRequestError,
    ExchangeNetworkError,
    ExchangeSnapshot,
    Fill,
    OrderRequest,
    OrderStatus,
    OrderType,
    TimeInForce,
)


@runtime_checkable
class SignedHttpClient(Protocol):
    async def request_json(
        self,
        method: str,
        path: str,
        params: Mapping[str, str] | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> Any:
        """Send a signed exchange request and decode JSON."""


def ms_to_datetime(value: str | int | None) -> datetime | None:
    if value in (None, "", "0"):
        return None
    return datetime.fromtimestamp(int(value) / 1000, tz=UTC)


def _decimal(value: str | float | Decimal | None, default: Decimal = Decimal(0)) -> Decimal:
    if value in (None, ""):
        return default
    return Decimal(str(value))


def _require(response: Any, mapper) -> ExchangeSnapshot:
    if not isinstance(response, Mapping):
        raise ExchangeNetworkError("exchange returned a non-object response")
    return mapper(response)


class BinanceOrderAdapter:
    """Binance spot REST adapter behind the exchange-agnostic contract."""

    STATUS_MAP: ClassVar[Mapping[str, OrderStatus]] = {
        "NEW": OrderStatus.NEW,
        "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED,
        "FILLED": OrderStatus.FILLED,
        "CANCELED": OrderStatus.CANCELED,
        "REJECTED": OrderStatus.REJECTED,
        "EXPIRED": OrderStatus.FAILED,
    }

    def __init__(self, client: SignedHttpClient, exchange: str = "binance"):
        self.client = client
        self.exchange = exchange

    async def submit_order(self, request: OrderRequest) -> ExchangeSnapshot:
        params = {
            "symbol": request.symbol,
            "side": request.side.value.upper(),
            "type": request.order_type.value.upper(),
            "newClientOrderId": request.client_order_id,
        }
        if request.order_type == OrderType.LIMIT:
            params.update({"quantity": str(request.quantity), "price": str(request.price)})
        else:
            params["quantity"] = str(request.quantity)
        params["newOrderRespType"] = "FULL"
        try:
            response = await self.client.request_json("POST", "/api/v3/order", params=params)
        except ExchangeInvalidRequestError:
            raise
        except Exception as error:
            raise ExchangeNetworkError("Binance submit failed") from error
        return _require(response, self._snapshot)

    async def cancel_order(
        self, symbol: str, exchange_order_id: str | None, client_order_id: str
    ) -> ExchangeSnapshot:
        params: dict[str, str] = {"symbol": symbol}
        if exchange_order_id:
            params["orderId"] = exchange_order_id
        else:
            params["origClientOrderId"] = client_order_id
        try:
            response = await self.client.request_json("DELETE", "/api/v3/order", params=params)
        except ExchangeInvalidRequestError:
            raise
        except Exception as error:
            raise ExchangeNetworkError("Binance cancel failed") from error
        return _require(response, self._snapshot)

    async def fetch_order(
        self, symbol: str, exchange_order_id: str | None, client_order_id: str
    ) -> ExchangeSnapshot | None:
        params: dict[str, str] = {"symbol": symbol}
        if exchange_order_id:
            params["orderId"] = exchange_order_id
        else:
            params["origClientOrderId"] = client_order_id
        try:
            response = await self.client.request_json("GET", "/api/v3/order", params=params)
        except ExchangeInvalidRequestError as error:
            if "Unknown order" in str(error):
                return None
            raise
        except Exception as error:
            raise ExchangeNetworkError("Binance fetch failed") from error
        return _require(response, self._snapshot)

    def _snapshot(self, response: Mapping[str, Any]) -> ExchangeSnapshot:
        status = self.STATUS_MAP.get(str(response.get("status")), OrderStatus.UNKNOWN)
        fills = tuple(
            Fill(
                fill_id=str(response.get("orderId")) + ":" + str(index),
                quantity=_decimal(trade.get("qty")),
                price=_decimal(trade.get("price")),
                filled_at=ms_to_datetime(trade.get("time")) or datetime.now(UTC),
            )
            for index, trade in enumerate(response.get("fills", []), start=1)
        )
        return ExchangeSnapshot(
            exchange_order_id=str(response["orderId"]),
            client_order_id=str(response.get("clientOrderId") or ""),
            status=status,
            filled_quantity=_decimal(response.get("executedQty")),
            cumulative_quote=_decimal(response.get("cummulativeQuoteQty")),
            fills=fills,
            reason=str(response.get("reason")) if response.get("reason") else None,
            observed_at=ms_to_datetime(response.get("updateTime")) or datetime.now(UTC),
        )


class OkxOrderAdapter:
    """OKX v5 spot REST adapter behind the exchange-agnostic contract."""

    STATUS_MAP: ClassVar[Mapping[str, OrderStatus]] = {
        "live": OrderStatus.NEW,
        "partially_filled": OrderStatus.PARTIALLY_FILLED,
        "filled": OrderStatus.FILLED,
        "canceled": OrderStatus.CANCELED,
        "mCanceled": OrderStatus.CANCELED,
        "rejected": OrderStatus.REJECTED,
    }

    def __init__(self, client: SignedHttpClient, exchange: str = "okx"):
        self.client = client
        self.exchange = exchange

    async def submit_order(self, request: OrderRequest) -> ExchangeSnapshot:
        payload = {
            "instId": self._instrument(request.symbol),
            "tdMode": "cash",
            "side": request.side.value,
            "ordType": request.order_type.value,
            "sz": str(request.quantity),
            "clOrdId": request.client_order_id,
        }
        if request.order_type == OrderType.LIMIT:
            payload["px"] = str(request.price)
        if request.time_in_force != TimeInForce.GTC:
            payload["ordType"] = f"{request.order_type.value}_{request.time_in_force.value}"
        try:
            response = await self.client.request_json("POST", "/api/v5/trade/order", payload=payload)
        except ExchangeInvalidRequestError:
            raise
        except Exception as error:
            raise ExchangeNetworkError("OKX submit failed") from error
        return _require(_okx_data(response)[0], self._snapshot)

    async def cancel_order(
        self, symbol: str, exchange_order_id: str | None, client_order_id: str
    ) -> ExchangeSnapshot:
        payload: dict[str, str] = {"instId": self._instrument(symbol)}
        if exchange_order_id:
            payload["ordId"] = exchange_order_id
        else:
            payload["clOrdId"] = client_order_id
        try:
            response = await self.client.request_json("POST", "/api/v5/trade/cancel-order", payload=payload)
        except ExchangeInvalidRequestError:
            raise
        except Exception as error:
            raise ExchangeNetworkError("OKX cancel failed") from error
        return _require(_okx_data(response), self._snapshot)

    async def fetch_order(
        self, symbol: str, exchange_order_id: str | None, client_order_id: str
    ) -> ExchangeSnapshot | None:
        params: dict[str, str] = {"instId": self._instrument(symbol)}
        if exchange_order_id:
            params["ordId"] = exchange_order_id
        else:
            params["clOrdId"] = client_order_id
        try:
            response = await self.client.request_json("GET", "/api/v5/trade/order", params=params)
        except ExchangeInvalidRequestError as error:
            if "Order does not exist" in str(error):
                return None
            raise
        except Exception as error:
            raise ExchangeNetworkError("OKX fetch failed") from error
        data = _okx_data(response)
        if data is None:
            return None
        return _require(data[0], self._snapshot)

    def _instrument(self, symbol: str) -> str:
        if "-" in symbol:
            return symbol.upper()
        quote_candidates = ("USDT", "USD", "USDC", "BTC", "ETH")
        for quote in quote_candidates:
            if symbol.endswith(quote):
                return f"{symbol[: -len(quote)]}-{quote}".upper()
        return symbol.upper()

    def _snapshot(self, response: Mapping[str, Any]) -> ExchangeSnapshot:
        status = self.STATUS_MAP.get(str(response.get("state")), OrderStatus.UNKNOWN)
        average_price = _decimal(response.get("avgPx"), Decimal(0))
        filled_quantity = _decimal(response.get("accFillSz"))
        cumulative_quote = (average_price or _decimal(response.get("fillPx"), Decimal(0))) * filled_quantity
        return ExchangeSnapshot(
            exchange_order_id=str(response.get("ordId") or ""),
            client_order_id=str(response.get("clOrdId") or ""),
            status=status,
            filled_quantity=filled_quantity,
            cumulative_quote=cumulative_quote,
            average_fill_price=average_price or None,
            reason=str(response.get("sCode")) if response.get("sCode") not in (None, "0") else None,
            observed_at=datetime.now(UTC),
        )


def _okx_data(response: Any) -> Any:
    if not isinstance(response, Mapping):
        raise ExchangeNetworkError("OKX returned a non-object response")
    code = str(response.get("code", "1"))
    if code != "0":
        message = str(response.get("msg", "OKX request rejected"))
        raise ExchangeInvalidRequestError(f"OKX {code}: {message}")
    return response.get("data")


def deterministic_client_order_id(request: OrderRequest) -> str:
    seed = request.idempotency_key
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]
