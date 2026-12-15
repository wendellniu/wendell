"""Reusable market data service.

Orchestrates the exchange adapter, historical store and real-time snapshot cache.
This is the single entry point consumed by strategy, order execution, risk and
backtest modules: they never talk to an exchange adapter or database directly.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import datetime, timezone

from app.config import Settings
from app.domain.interfaces import CandleStore, ExchangeAdapter, SnapshotStore
from app.domain.models import Candle, MarketEvent, OrderBook, Ticker, Trade
from app.logging_setup import get_logger

from .adapter import build_adapter
from .cache import (
    InMemorySnapshotStore,
    RedisSnapshotStore,
    candle_to_dict,
    orderbook_to_dict,
    ticker_to_dict,
    trade_to_dict,
)
from .repository import InMemoryCandleRepository, SqlAlchemyCandleRepository

logger = get_logger(__name__)


class MarketDataService:
    def __init__(
        self,
        adapter: ExchangeAdapter,
        candle_store: CandleStore,
        snapshot_store: SnapshotStore,
    ) -> None:
        self.adapter = adapter
        self.candle_store = candle_store
        self.snapshot_store = snapshot_store

    @classmethod
    def build(cls, settings: Settings, **adapter_kwargs: object) -> "MarketDataService":
        """Build the service from settings; in-memory stores need no external services."""
        adapter = build_adapter(settings, **adapter_kwargs)
        if settings.database_url:
            from app.database import DatabaseSessionManager

            manager = DatabaseSessionManager(settings.database_url)
            candle_store = SqlAlchemyCandleRepository.from_engine(manager._engine)
        else:
            candle_store = InMemoryCandleRepository()
        if settings.redis_url:
            from app.redis_client import RedisManager

            snapshot_store = RedisSnapshotStore(RedisManager(settings.redis_url).client)
        else:
            snapshot_store = InMemorySnapshotStore()
        return cls(adapter, candle_store, snapshot_store)

    async def fetch_and_store_candles(
        self, symbol: str, interval: str, limit: int = 500, *, persist: bool = True
    ) -> list[Candle]:
        """Pull candles from the exchange, persist them and cache the latest snapshot."""
        candles = await self.adapter.fetch_candles(symbol, interval, limit)
        if persist:
            written = await self.candle_store.upsert_candles(candles)
            logger.info(
                "persisted %s %s candles (%s fetched, %s changed)",
                symbol, interval, len(candles), written,
            )
        if candles:
            await self.snapshot_store.set(
                symbol, f"candle:{interval}", candle_to_dict(candles[-1])
            )
        return candles

    async def get_candles(
        self,
        symbol: str,
        interval: str,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
        *,
        fallback_to_exchange: bool = False,
    ) -> list[Candle]:
        """Query stored OHLCV. Optionally backfill from the exchange when empty."""
        candles = await self.candle_store.query_candles(symbol, interval, start, end, limit)
        if not candles and fallback_to_exchange:
            logger.info("no stored candles for %s %s; backfilling", symbol, interval)
            candles = await self.fetch_and_store_candles(symbol, interval, limit)
            candles = [
                c for c in candles
                if (start is None or c.open_time >= start)
                and (end is None or c.open_time <= end)
            ][:limit]
        return candles

    async def refresh_ticker(self, symbol: str) -> Ticker:
        ticker = await self.adapter.fetch_ticker(symbol)
        await self.snapshot_store.set(symbol, "ticker", ticker_to_dict(ticker))
        return ticker

    async def refresh_order_book(self, symbol: str, depth: int = 20) -> OrderBook:
        book = await self.adapter.fetch_order_book(symbol, depth)
        await self.snapshot_store.set(symbol, "orderbook", orderbook_to_dict(book))
        return book

    async def refresh_trades(self, symbol: str, limit: int = 100) -> list[Trade]:
        trades = await self.adapter.fetch_trades(symbol, limit)
        if trades:
            await self.snapshot_store.set(symbol, "trades", [trade_to_dict(t) for t in trades])
        return trades

    async def get_snapshot(self, symbol: str, kind: str) -> dict | list | None:
        """Fast real-time snapshot lookup for strategy/Dashboard consumers."""
        return await self.snapshot_store.get(symbol, kind)

    async def stream(
        self, symbol: str, channels: Sequence[str]
    ) -> AsyncIterator[MarketEvent]:
        """Yield real-time events while keeping snapshots fresh in the cache."""
        async for event in self.adapter.subscribe(symbol, channels):
            await self._cache_event(event)
            yield event

    async def subscribe(
        self,
        symbol: str,
        channels: Sequence[str],
        callback: Callable[[MarketEvent], Awaitable[None]] | None = None,
    ) -> None:
        """Run a continuous subscription, dispatching each event to ``callback``."""
        async for event in self.stream(symbol, channels):
            if callback is not None:
                await callback(event)

    async def _cache_event(self, event: MarketEvent) -> None:
        payload = event.payload
        if event.type == "candle":
            await self.snapshot_store.set(
                event.symbol, "candle:live", dict(payload)
            )
            # Persist closed candles only, keeping history queryable by strategies/backtests.
            if payload.get("closed") and {"open_time", "open", "high", "low", "close", "volume"} <= payload.keys():
                interval = payload.get("interval", "1m")
                try:
                    candle = Candle(
                        symbol=event.symbol, interval=str(interval),
                        open_time=datetime.fromtimestamp(
                            int(payload["open_time"]) / 1000, tz=timezone.utc
                        ),
                        open=payload["open"], high=payload["high"], low=payload["low"],
                        close=payload["close"], volume=payload["volume"], closed=True,
                    )
                    await self.candle_store.upsert_candles([candle])
                except (ValueError, TypeError, KeyError) as exc:
                    logger.warning("skipped malformed candle event: %s", exc)
        elif event.type == "ticker":
            await self.snapshot_store.set(event.symbol, "ticker", dict(payload))
        elif event.type == "orderbook":
            await self.snapshot_store.set(event.symbol, "orderbook", dict(payload))
        elif event.type == "trade":
            await self.snapshot_store.set(event.symbol, "trade", dict(payload))

    async def close(self) -> None:
        await self.adapter.close()
        await self.candle_store.close()
        await self.snapshot_store.close()
