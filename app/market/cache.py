"""Real-time snapshot stores: Redis and in-memory."""
from __future__ import annotations

import json
from typing import Any

from app.domain.models import Candle, OrderBook, Ticker, Trade
from app.market.errors import MarketError


def _serialize(value: dict[str, Any]) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)


class InMemorySnapshotStore:
    """Mirrors RedisSnapshotStore semantics (JSON-safe values) without a server."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str], Any] = {}

    async def set(self, symbol: str, kind: str, value: dict[str, Any]) -> None:
        # Round-trip through JSON so callers see the same primitive types as Redis.
        self._data[(symbol, kind)] = json.loads(_serialize(value))

    async def get(self, symbol: str, kind: str) -> Any | None:
        return self._data.get((symbol, kind))

    async def close(self) -> None:
        self._data.clear()


class RedisSnapshotStore:
    """Redis-backed snapshot store with a short TTL for stale-data protection."""

    def __init__(self, client: Any, ttl_seconds: int = 120) -> None:
        self._client = client
        self._ttl = ttl_seconds

    @staticmethod
    def _key(symbol: str, kind: str) -> str:
        return f"market:{symbol}:{kind}"

    async def set(self, symbol: str, kind: str, value: dict[str, Any]) -> None:
        try:
            await self._client.set(
                self._key(symbol, kind), _serialize(value), ex=self._ttl
            )
        except Exception as exc:  # noqa: BLE001
            raise MarketError(f"failed to write snapshot to Redis: {exc}") from exc

    async def get(self, symbol: str, kind: str) -> dict[str, Any] | None:
        try:
            raw = await self._client.get(self._key(symbol, kind))
        except Exception as exc:  # noqa: BLE001
            raise MarketError(f"failed to read snapshot from Redis: {exc}") from exc
        return json.loads(raw) if raw else None

    async def close(self) -> None:
        close = getattr(self._client, "aclose", None)
        if close is not None:
            await close()


def candle_to_dict(candle: Candle) -> dict[str, Any]:
    return {
        "symbol": candle.symbol, "interval": candle.interval,
        "open_time": candle.open_time_ms, "open": str(candle.open),
        "high": str(candle.high), "low": str(candle.low), "close": str(candle.close),
        "volume": str(candle.volume), "closed": candle.closed,
    }


def ticker_to_dict(ticker: Ticker) -> dict[str, Any]:
    return {
        "symbol": ticker.symbol, "last_price": str(ticker.last_price),
        "bid": str(ticker.bid) if ticker.bid is not None else None,
        "ask": str(ticker.ask) if ticker.ask is not None else None,
        "volume_24h": str(ticker.volume_24h),
        "price_change_pct": str(ticker.price_change_pct),
        "timestamp": int(ticker.timestamp.timestamp() * 1000),
    }


def orderbook_to_dict(book: OrderBook) -> dict[str, Any]:
    return {
        "symbol": book.symbol,
        "bids": [[str(l.price), str(l.quantity)] for l in book.bids],
        "asks": [[str(l.price), str(l.quantity)] for l in book.asks],
        "last_update_id": book.last_update_id,
    }


def trade_to_dict(trade: Trade) -> dict[str, Any]:
    return {
        "symbol": trade.symbol, "trade_id": trade.trade_id,
        "price": str(trade.price), "quantity": str(trade.quantity),
        "side": trade.side, "timestamp": int(trade.timestamp.timestamp() * 1000),
    }
