from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest

from app.domain.interfaces import CandleStore, ExchangeAdapter, SnapshotStore
from app.domain.models import MarketEvent
from app.market.adapter import (
    BinanceAdapter,
    MockAdapter,
    OkxAdapter,
    interval_ms,
)
from app.market.errors import (
    ExchangeResponseError,
    InvalidSymbolError,
    MarketConnectionError,
)
from app.market.rate_limit import TokenBucket
from app.market.websocket import ReconnectingStream


class FakeWS:
    def __init__(self, messages: list[str]) -> None:
        self._messages = messages
        self.closed = False

    def __aiter__(self):
        async def gen():
            for message in self._messages:
                yield message
        return gen()

    async def close(self) -> None:
        self.closed = True


def test_protocol_conformance(adapter: MockAdapter) -> None:
    from app.market.cache import InMemorySnapshotStore
    from app.market.repository import InMemoryCandleRepository

    assert isinstance(adapter, ExchangeAdapter)
    assert isinstance(InMemoryCandleRepository(), CandleStore)
    assert isinstance(InMemorySnapshotStore(), SnapshotStore)


@pytest.mark.asyncio
async def test_mock_candles_deterministic(adapter: MockAdapter) -> None:
    first = await adapter.fetch_candles("BTCUSDT", "1m", 25)
    second = await adapter.fetch_candles("BTCUSDT", "1m", 25)
    assert first == second
    assert len(first) == 25
    assert all(c.high >= c.low and c.high >= c.open and c.close <= c.high for c in first)
    assert [c.open_time_ms for c in first] == sorted(c.open_time_ms for c in first)
    assert (first[1].open_time_ms - first[0].open_time_ms) == 60_000


@pytest.mark.asyncio
async def test_mock_orderbook_ticker_trades(adapter: MockAdapter) -> None:
    book = await adapter.fetch_order_book("BTCUSDT", 10)
    ticker = await adapter.fetch_ticker("BTCUSDT")
    trades = await adapter.fetch_trades("BTCUSDT", 5)
    assert len(book.bids) == len(book.asks) == 10
    assert book.bids[0].price < book.asks[0].price
    assert ticker.last_price > 0
    assert len(trades) == 5


def test_unsupported_interval_rejected() -> None:
    with pytest.raises(InvalidSymbolError):
        interval_ms("2s")


@pytest.mark.asyncio
async def test_rate_limiter_throttles(monkeypatch) -> None:
    bucket = TokenBucket(rate=10, capacity=1)
    await bucket.acquire()
    started = time.monotonic()
    await bucket.acquire()
    elapsed = time.monotonic() - started
    assert elapsed >= 0.08, f"second acquire returned too early: {elapsed}"


@pytest.mark.asyncio
async def test_binance_rest_parsing(settings) -> None:
    kline = [1_700_000_000_000, "100", "105", "95", "102", "12.5"] + [0] * 5
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if request.url.path.endswith("/klines"):
            return httpx.Response(200, json=[kline])
        if request.url.path.endswith("/ticker/24hr"):
            return httpx.Response(200, json={
                "lastPrice": "101", "bidPrice": "100.9", "askPrice": "101.1",
                "volume": "5000", "priceChangePercent": "1.5",
            })
        return httpx.Response(404, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = BinanceAdapter(settings, client=client)
    candles = await adapter.fetch_candles("BTCUSDT", "1m", 1)
    assert candles[0].close == pytest.approx(102)
    assert candles[0].volume == pytest.approx(12.5)
    ticker = await adapter.fetch_ticker("BTCUSDT")
    assert ticker.last_price == pytest.approx(101)
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_rest_retry_and_error_mapping(settings) -> None:
    attempts = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(429, json={"msg": "too many requests"})
        if attempts["n"] == 2:
            return httpx.Response(500, json={"msg": "boom"})
        return httpx.Response(200, json=[["1", "10", "12", "9", "11", "1"]])

    client = httpx.AsyncClient(transport=httpx.MockTransport(flaky))
    adapter = BinanceAdapter(settings, client=client)  # max_retries=2
    with pytest.raises(ExchangeResponseError):
        await adapter.fetch_candles("BTCUSDT", "1m", 1)
    assert attempts["n"] == 2  # retried once after the 429


@pytest.mark.asyncio
async def test_network_error_mapped(settings) -> None:
    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    client = httpx.AsyncClient(transport=httpx.MockTransport(failing))
    adapter = BinanceAdapter(settings, client=client)
    with pytest.raises(MarketConnectionError):
        await adapter.fetch_ticker("BTCUSDT")


@pytest.mark.asyncio
async def test_okx_payload_helpers() -> None:
    assert OkxAdapter._okx_data({"code": "0", "data": [1]}) == [1]
    with pytest.raises(ExchangeResponseError):
        OkxAdapter._okx_data({"code": "1", "msg": "bad"})
    event = OkxAdapter._parse_channel_message(json.dumps({
        "arg": {"channel": "candle1m", "instId": "BTC-USDT"},
        "data": [["1700000000000", "100", "105", "95", "102", "12", "0", "0", "1"]],
    }), "BTC-USDT")
    assert event is not None and event.type == "candle"
    assert event.payload["close"] == "102"


@pytest.mark.asyncio
async def test_websocket_reconnect_with_backoff(settings) -> None:
    connects = {"n": 0}

    async def connect():
        connects["n"] += 1
        if connects["n"] < 3:
            raise ConnectionError("drop")
        return FakeWS([
            json.dumps({"stream": "btcusdt@trade", "data": {
                "e": "trade", "s": "BTCUSDT", "p": "100", "q": "1", "t": 7,
            }}),
        ])

    stream = ReconnectingStream(
        connect, BinanceAdapter._parse_stream_message,
        base_delay=0.01, max_delay=0.02,
    )
    events: list[MarketEvent] = []
    async for event in stream.events():
        events.append(event)
        if len(events) == 1:
            break
    assert connects["n"] == 3
    assert events[0].type == "trade" and events[0].payload["trade_id"] == 7
