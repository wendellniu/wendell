"""Module boundary contracts.

These protocols are the shared SEAM between the market module and the strategy,
execution, risk and backtest modules. Adapters implement ``ExchangeAdapter``;
storage backends implement ``CandleStore`` / ``SnapshotStore``. Consumers depend
only on these protocols, never on a concrete exchange SDK or database driver.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from .models import Candle, MarketEvent, OrderBook, Ticker, Trade


@runtime_checkable
class ExchangeAdapter(Protocol):
    """Normalized interface every exchange adapter must satisfy."""

    name: str

    async def fetch_candles(
        self, symbol: str, interval: str, limit: int = 500, since: datetime | None = None
    ) -> list[Candle]: ...

    async def fetch_trades(self, symbol: str, limit: int = 100) -> list[Trade]: ...

    async def fetch_order_book(self, symbol: str, depth: int = 20) -> OrderBook: ...

    async def fetch_ticker(self, symbol: str) -> Ticker: ...

    def subscribe(self, symbol: str, channels: Sequence[str]) -> AsyncIterator[MarketEvent]: ...

    async def close(self) -> None: ...


@runtime_checkable
class CandleStore(Protocol):
    """Persistence boundary for historical OHLCV data."""

    async def upsert_candles(self, candles: Sequence[Candle]) -> int: ...

    async def query_candles(
        self,
        symbol: str,
        interval: str,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> list[Candle]: ...

    async def close(self) -> None: ...


@runtime_checkable
class SnapshotStore(Protocol):
    """Fast key/value boundary for real-time snapshots (Redis-backed in prod)."""

    async def set(self, symbol: str, kind: str, value: dict[str, Any]) -> None: ...

    async def get(self, symbol: str, kind: str) -> dict[str, Any] | None: ...

    async def close(self) -> None: ...
