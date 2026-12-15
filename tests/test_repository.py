from __future__ import annotations

import pytest

from app.market.adapter import MockAdapter
from app.market.repository import InMemoryCandleRepository


@pytest.mark.asyncio
async def test_inmemory_repository_dedup_and_range(adapter: MockAdapter) -> None:
    repo = InMemoryCandleRepository()
    candles = await adapter.fetch_candles("ETHUSDT", "5m", 6)
    assert await repo.upsert_candles(candles) == 6
    assert await repo.upsert_candles(candles) == 0  # unchanged

    result = await repo.query_candles(
        "ETHUSDT", "5m", start=candles[2].open_time, end=candles[4].open_time
    )
    assert result == candles[2:5]
    assert await repo.query_candles("ETHUSDT", "1m") == []


@pytest.mark.asyncio
async def test_sqlalchemy_repository_roundtrip(adapter: MockAdapter) -> None:
    aiosqlite = pytest.importorskip("aiosqlite")  # noqa: F401
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.market.repository import SqlAlchemyCandleRepository

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    repo = SqlAlchemyCandleRepository.from_engine(engine)
    await repo.init_schema()

    candles = await adapter.fetch_candles("BTCUSDT", "1m", 4)
    assert await repo.upsert_candles(candles) == 4
    assert await repo.upsert_candles(candles) == 4  # updates existing rows
    stored = await repo.query_candles("BTCUSDT", "1m")
    assert [c.open_time_ms for c in stored] == [c.open_time_ms for c in candles]
    assert stored[0].close == candles[0].close
    await repo.close()
