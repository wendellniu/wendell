from __future__ import annotations

import pytest

from app.market.adapter import MockAdapter
from app.market.service import MarketDataService
from tests.conftest import ANCHOR_MS


@pytest.mark.asyncio
async def test_full_pull_write_query_flow(service: MarketDataService) -> None:
    fetched = await service.fetch_and_store_candles("BTCUSDT", "1m", 10)
    assert len(fetched) == 10

    # The same stored series is returned to any downstream consumer.
    strategy_view = await service.get_candles("BTCUSDT", "1m", limit=10)
    backtest_view = await service.get_candles("BTCUSDT", "1m", limit=10)
    assert strategy_view == backtest_view == fetched

    snapshot = await service.get_snapshot("BTCUSDT", "candle:1m")
    assert snapshot is not None and snapshot["close"] == str(fetched[-1].close)


@pytest.mark.asyncio
async def test_upsert_is_idempotent(service: MarketDataService) -> None:
    await service.fetch_and_store_candles("BTCUSDT", "1m", 5)
    await service.fetch_and_store_candles("BTCUSDT", "1m", 5)
    stored = await service.get_candles("BTCUSDT", "1m", limit=100)
    assert len(stored) == 5  # no duplicates on repeated pulls


@pytest.mark.asyncio
async def test_ticker_orderbook_snapshot(service: MarketDataService) -> None:
    ticker = await service.refresh_ticker("BTCUSDT")
    cached = await service.get_snapshot("BTCUSDT", "ticker")
    assert cached is not None and cached["last_price"] == str(ticker.last_price)

    book = await service.refresh_order_book("BTCUSDT", 5)
    assert len(book.bids) == len(book.asks) == 5


@pytest.mark.asyncio
async def test_stream_updates_cache(settings, service: MarketDataService) -> None:
    service.adapter = MockAdapter(
        settings, anchor_ms=ANCHOR_MS, emit_interval=0, max_events=3
    )
    seen = []
    async for event in service.stream("BTCUSDT", ["ticker"]):
        seen.append(event)
    assert len(seen) == 3
    cached = await service.get_snapshot("BTCUSDT", "ticker")
    assert cached is not None and cached["last_price"] == str(
        seen[-1].payload["last_price"]
    )


@pytest.mark.asyncio
async def test_backfill_when_store_empty(service: MarketDataService) -> None:
    candles = await service.get_candles("BTCUSDT", "1m", limit=4, fallback_to_exchange=True)
    assert len(candles) == 4
    assert await service.get_candles("BTCUSDT", "1m", limit=4) == candles
