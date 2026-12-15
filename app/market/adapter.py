"""Exchange adapters.

All external exchange interaction lives here. Business modules consume only the
normalized models and the ``ExchangeAdapter`` protocol from ``app.domain``.

Implemented adapters:
  * ``BinanceAdapter`` — Binance spot REST + public WebSocket streams.
  * ``OkxAdapter``     — OKX spot REST + public WebSocket streams.
  * ``MockAdapter``    — deterministic synthetic data for offline runs/tests.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import random
import time
from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import httpx

from app.config import Settings
from app.domain.models import (
    Candle,
    MarketEvent,
    OrderBook,
    OrderBookLevel,
    Ticker,
    Trade,
)
from app.logging_setup import get_logger

from .errors import (
    ExchangeResponseError,
    InvalidSymbolError,
    MarketConnectionError,
    RateLimitError,
)
from .rate_limit import TokenBucket
from .websocket import ReconnectingStream

logger = get_logger(__name__)

BASE_INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "6h": 21_600_000,
    "12h": 43_200_000,
    "1d": 86_400_000,
    "1w": 604_800_000,
}

OKX_BAR = {
    "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "1H", "2h": "2H", "4h": "4H", "6h": "6H", "12h": "12H",
    "1d": "1D", "1w": "1W",
}


def interval_ms(interval: str) -> int:
    try:
        return BASE_INTERVAL_MS[interval]
    except KeyError as exc:
        raise InvalidSymbolError(f"unsupported interval: {interval}") from exc


def _ms_to_dt(ms: int | float | str) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)


class BaseAdapter:
    """Shared REST plumbing: rate limiting, retries and error translation."""

    name = "base"

    def __init__(
        self,
        settings: Settings,
        *,
        limiter: TokenBucket | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._limiter = limiter or TokenBucket(
            settings.rate_limit, settings.rate_capacity
        )
        self._client = client
        self._owns_client = client is None

    async def _client_instance(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.settings.request_timeout)
            )
        return self._client

    async def _get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        client = await self._client_instance()
        last_error: Exception | None = None
        for attempt in range(1, self.settings.max_retries + 1):
            await self._limiter.acquire()
            try:
                response = await client.get(url, params=params)
                if response.status_code == 429:
                    raise RateLimitError(f"{self.name} rate limited the request")
                response.raise_for_status()
                return response.json()
            except (RateLimitError, httpx.HTTPStatusError, httpx.RequestError) as exc:
                last_error = exc
                if attempt == self.settings.max_retries:
                    break
                delay = self.settings.retry_backoff * (2 ** (attempt - 1))
                logger.warning(
                    "%s request failed (attempt %s/%s), retrying in %.2fs: %s",
                    self.name, attempt, self.settings.max_retries, delay, exc,
                )
                await asyncio.sleep(delay)
        raise self._translate_error(last_error)

    @staticmethod
    def _translate_error(exc: Exception | None) -> MarketConnectionError | ExchangeResponseError:
        if isinstance(exc, httpx.RequestError):
            return MarketConnectionError(f"network failure: {exc}")
        if isinstance(exc, httpx.HTTPStatusError):
            return ExchangeResponseError(f"HTTP {exc.response.status_code}: {exc}")
        if isinstance(exc, RateLimitError):
            return exc
        return ExchangeResponseError(f"request failed: {exc}")

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None


class BinanceAdapter(BaseAdapter):
    """Binance spot adapter (REST + public market streams)."""

    name = "binance"
    REST_BASE = "https://api.binance.com"
    WS_BASE = "wss://stream.binance.com:9443/stream"

    async def fetch_candles(
        self, symbol: str, interval: str, limit: int = 500, since: datetime | None = None
    ) -> list[Candle]:
        interval_ms(interval)  # validate
        params: dict[str, Any] = {"symbol": symbol, "interval": interval, "limit": limit}
        if since is not None:
            params["startTime"] = int(since.timestamp() * 1000)
        rows = await self._get_json(f"{self.REST_BASE}/api/v3/klines", params)
        if not isinstance(rows, list):
            raise ExchangeResponseError("unexpected klines payload")
        return [
            Candle(
                symbol=symbol,
                interval=interval,
                open_time=_ms_to_dt(row[0]),
                open=row[1],
                high=row[2],
                low=row[3],
                close=row[4],
                volume=row[5],
                closed=True,
            )
            for row in rows
        ]

    async def fetch_trades(self, symbol: str, limit: int = 100) -> list[Trade]:
        rows = await self._get_json(
            f"{self.REST_BASE}/api/v3/trades", {"symbol": symbol, "limit": limit}
        )
        return [
            Trade(
                symbol=symbol,
                trade_id=str(row["id"]),
                price=row["price"],
                quantity=row["qty"],
                side="buy" if row["isBuyerMaker"] is False else "sell",
                timestamp=_ms_to_dt(row["time"]),
            )
            for row in rows
        ]

    async def fetch_order_book(self, symbol: str, depth: int = 20) -> OrderBook:
        data = await self._get_json(
            f"{self.REST_BASE}/api/v3/depth", {"symbol": symbol, "limit": depth}
        )
        return OrderBook(
            symbol=symbol,
            bids=[OrderBookLevel(price=p, quantity=q) for p, q in data["bids"]],
            asks=[OrderBookLevel(price=p, quantity=q) for p, q in data["asks"]],
            last_update_id=int(data["lastUpdateId"]),
        )

    async def fetch_ticker(self, symbol: str) -> Ticker:
        data = await self._get_json(
            f"{self.REST_BASE}/api/v3/ticker/24hr", {"symbol": symbol}
        )
        return Ticker(
            symbol=symbol,
            last_price=data["lastPrice"],
            bid=data.get("bidPrice"),
            ask=data.get("askPrice"),
            volume_24h=data["volume"],
            price_change_pct=data["priceChangePercent"],
        )

    def subscribe(self, symbol: str, channels: Sequence[str]) -> AsyncIterator[MarketEvent]:
        streams = "/".join(f"{symbol.lower()}@{ch}" for ch in channels)
        url = f"{self.WS_BASE}?streams={streams}"

        async def connect() -> Any:
            import websockets

            return await websockets.connect(url)

        def parse(raw: str) -> MarketEvent | None:
            return self._parse_stream_message(raw)

        stream = ReconnectingStream(
            connect,
            parse,
            base_delay=self.settings.ws_reconnect_base_delay,
            max_delay=self.settings.ws_reconnect_max_delay,
        )
        return stream.events()

    @staticmethod
    def _parse_stream_message(raw: str) -> MarketEvent | None:
        msg = json.loads(raw)
        data = msg.get("data", msg)
        stream_name = msg.get("stream", "")
        event_type = data.get("e")
        symbol = data.get("s", "")
        if event_type == "kline":
            k = data["k"]
            payload = {
                "open_time": k["t"],
                "open": k["o"], "high": k["h"], "low": k["l"],
                "close": k["c"], "volume": k["v"], "closed": k["x"],
            }
            return MarketEvent(type="candle", symbol=symbol, exchange="binance", payload=payload)
        if event_type == "trade":
            return MarketEvent(
                type="trade", symbol=symbol, exchange="binance",
                payload={"price": data["p"], "quantity": data["q"], "trade_id": data["t"]},
            )
        if event_type in ("depthUpdate", "partialBookDepth"):
            return MarketEvent(
                type="orderbook", symbol=symbol, exchange="binance",
                payload={"bids": data.get("b", []), "asks": data.get("a", [])},
            )
        if "kline_" in stream_name or "@ticker" in stream_name:
            logger.debug("ignoring binance stream %s", stream_name)
        return None


class OkxAdapter(BaseAdapter):
    """OKX spot adapter (REST + public market channels)."""

    name = "okx"
    REST_BASE = "https://www.okx.com"
    WS_BASE = "wss://ws.okx.com:8443/ws/v5/public"

    @staticmethod
    def _symbol(symbol: str) -> str:
        # Normalize BTCUSDT -> BTC-USDT for OKX.
        if "-" in symbol or "_" in symbol:
            return symbol
        for quote in ("USDT", "USDC", "BTC", "ETH"):
            if symbol.endswith(quote):
                return f"{symbol[:-len(quote)]}-{quote}"
        return symbol

    @staticmethod
    def _okx_data(payload: Any) -> list[Any]:
        if not isinstance(payload, dict) or payload.get("code") != "0":
            raise ExchangeResponseError(f"unexpected OKX response: {payload}")
        return payload.get("data", [])

    async def fetch_candles(
        self, symbol: str, interval: str, limit: int = 500, since: datetime | None = None
    ) -> list[Candle]:
        bar = OKX_BAR[interval_ms_name(interval)]
        inst = self._symbol(symbol)
        params: dict[str, Any] = {"instId": inst, "bar": bar, "limit": limit}
        if since is not None:
            params["after"] = str(int(since.timestamp() * 1000))
        rows = self._okx_data(
            await self._get_json(f"{self.REST_BASE}/api/v5/market/candles", params)
        )
        return [
            Candle(
                symbol=symbol,
                interval=interval,
                open_time=_ms_to_dt(row[0]),
                open=row[1], high=row[2], low=row[3], close=row[4], volume=row[5],
                closed=row[8] == "1",
            )
            for row in rows
        ]

    async def fetch_trades(self, symbol: str, limit: int = 100) -> list[Trade]:
        rows = self._okx_data(
            await self._get_json(
                f"{self.REST_BASE}/api/v5/market/trades",
                {"instId": self._symbol(symbol), "limit": limit},
            )
        )
        return [
            Trade(
                symbol=symbol,
                trade_id=str(row["tradeId"]),
                price=row["px"], quantity=row["sz"],
                side="buy" if row["side"] == "buy" else "sell",
                timestamp=_ms_to_dt(row["ts"]),
            )
            for row in rows
        ]

    async def fetch_order_book(self, symbol: str, depth: int = 20) -> OrderBook:
        rows = self._okx_data(
            await self._get_json(
                f"{self.REST_BASE}/api/v5/market/books",
                {"instId": self._symbol(symbol), "sz": min(depth, 400)},
            )
        )
        row = rows[0]
        return OrderBook(
            symbol=symbol,
            bids=[OrderBookLevel(price=b[0], quantity=b[1]) for b in row["bids"]],
            asks=[OrderBookLevel(price=a[0], quantity=a[1]) for a in row["asks"]],
            last_update_id=int(row.get("ts", 0)),
        )

    async def fetch_ticker(self, symbol: str) -> Ticker:
        rows = self._okx_data(
            await self._get_json(
                f"{self.REST_BASE}/api/v5/market/ticker", {"instId": self._symbol(symbol)}
            )
        )
        row = rows[0]
        last = Decimal(row["last"])
        open_24h = Decimal(row["open24h"])
        change = ((last - open_24h) / open_24h * 100) if open_24h else Decimal("0")
        return Ticker(
            symbol=symbol,
            last_price=last,
            bid=Decimal(row["bidPx"]) if row.get("bidPx") else None,
            ask=Decimal(row["askPx"]) if row.get("askPx") else None,
            volume_24h=Decimal(row["vol24h"]),
            price_change_pct=change,
        )

    def subscribe(self, symbol: str, channels: Sequence[str]) -> AsyncIterator[MarketEvent]:
        inst = self._symbol(symbol)
        args = [{"channel": ch, "instId": inst} for ch in channels]
        subscribe_msg = json.dumps({"op": "subscribe", "args": args})

        async def connect() -> Any:
            import websockets

            return await websockets.connect(self.WS_BASE)

        async def on_connect(ws: Any) -> None:
            await ws.send(subscribe_msg)

        def parse(raw: str) -> MarketEvent | None:
            return self._parse_channel_message(raw, symbol)

        stream = ReconnectingStream(
            connect, parse, on_connect=on_connect,
            base_delay=self.settings.ws_reconnect_base_delay,
            max_delay=self.settings.ws_reconnect_max_delay,
        )
        return stream.events()

    @staticmethod
    def _parse_channel_message(raw: str, fallback_symbol: str) -> MarketEvent | None:
        msg = json.loads(raw)
        if msg.get("event") == "error":
            raise ExchangeResponseError(f"OKX stream error: {msg}")
        arg = msg.get("arg", {})
        symbol = arg.get("instId", fallback_symbol)
        channel = arg.get("channel", "")
        data = msg.get("data") or []
        if not data:
            return None
        row = data[0]
        if channel.startswith("candle"):
            return MarketEvent(
                type="candle", symbol=symbol, exchange="okx",
                payload={
                    "open_time": row[0], "open": row[1], "high": row[2],
                    "low": row[3], "close": row[4], "volume": row[5], "closed": True,
                },
            )
        if channel == "trades":
            return MarketEvent(
                type="trade", symbol=symbol, exchange="okx",
                payload={
                    "trade_id": row["tradeId"], "price": row["px"],
                    "quantity": row["sz"], "side": row["side"], "timestamp": row["ts"],
                },
            )
        if channel.startswith("books"):
            return MarketEvent(
                type="orderbook", symbol=symbol, exchange="okx",
                payload={"bids": row["bids"], "asks": row["asks"]},
            )
        if channel == "tickers":
            return MarketEvent(
                type="ticker", symbol=symbol, exchange="okx",
                payload={"last_price": row["last"], "volume_24h": row["vol24h"]},
            )
        return None


def interval_ms_name(interval: str) -> str:
    """Validate an interval and return it (helper for OKX bar lookup)."""
    interval_ms(interval)
    return interval


class MockAdapter(BaseAdapter):
    """Deterministic synthetic adapter.

    Produces reproducible OHLCV/trade/book data so the full pull→write→query
    flow can run offline. No network, credentials or external services required.
    """

    name = "mock"

    def __init__(
        self,
        settings: Settings,
        *,
        limiter: TokenBucket | None = None,
        anchor_ms: int | None = None,
        emit_interval: float = 0.05,
        max_events: int | None = None,
    ) -> None:
        super().__init__(settings, limiter=limiter)
        self._anchor_ms = anchor_ms
        self._emit_interval = emit_interval
        self._max_events = max_events
        self._disconnect_after: int | None = None

    def simulate_disconnect(self, after_messages: int) -> None:
        """Force the mock stream to drop after N messages (reconnect test hook)."""
        self._disconnect_after = after_messages

    def _seed(self, symbol: str, interval: str) -> int:
        digest = hashlib.sha256(f"{symbol}:{interval}".encode()).digest()
        return int.from_bytes(digest[:8], "big")

    def _anchor(self, interval: str) -> int:
        step = interval_ms(interval)
        if self._anchor_ms is not None:
            return self._anchor_ms
        return int(time.time() * 1000) // step * step

    def _price_base(self, symbol: str) -> float:
        digest = hashlib.sha256(symbol.encode()).digest()
        return 50.0 + int.from_bytes(digest[:4], "big") % 300

    async def fetch_candles(
        self, symbol: str, interval: str, limit: int = 500, since: datetime | None = None
    ) -> list[Candle]:
        step = interval_ms(interval)
        anchor = self._anchor(interval)
        if since is not None:
            anchor = max(anchor, int(since.timestamp() * 1000) // step * step + limit * step)
        rng = random.Random(self._seed(symbol, interval) + anchor)
        base = self._price_base(symbol)
        price = base
        candles: list[Candle] = []
        for i in range(limit):
            open_time = anchor - (limit - 1 - i) * step
            o = price
            drift = rng.uniform(-0.004, 0.004)
            c = o * (1 + drift)
            high = max(o, c) * (1 + rng.uniform(0, 0.002))
            low = min(o, c) * (1 - rng.uniform(0, 0.002))
            volume = Decimal(str(round(rng.uniform(1, 50), 4)))
            candles.append(
                Candle(
                    symbol=symbol, interval=interval, open_time=_ms_to_dt(open_time),
                    open=Decimal(str(round(o, 6))), high=Decimal(str(round(high, 6))),
                    low=Decimal(str(round(low, 6))), close=Decimal(str(round(c, 6))),
                    volume=volume, closed=True,
                )
            )
            price = c
        return candles

    async def fetch_trades(self, symbol: str, limit: int = 100) -> list[Trade]:
        rng = random.Random(self._seed(symbol, "trade") + self._anchor("1m"))
        price = self._price_base(symbol)
        trades: list[Trade] = []
        ts = self._anchor("1m")
        for i in range(limit):
            price *= 1 + rng.uniform(-0.002, 0.002)
            trades.append(
                Trade(
                    symbol=symbol, trade_id=f"mock-{ts}-{i}",
                    price=Decimal(str(round(price, 6))),
                    quantity=Decimal(str(round(rng.uniform(0.01, 2), 4))),
                    side="buy" if rng.random() > 0.5 else "sell",
                    timestamp=_ms_to_dt(ts + i),
                )
            )
        return trades

    async def fetch_order_book(self, symbol: str, depth: int = 20) -> OrderBook:
        rng = random.Random(self._seed(symbol, "book") + self._anchor("1m"))
        mid = self._price_base(symbol)
        bids = [
            OrderBookLevel(
                price=Decimal(str(round(mid * (1 - 0.0001 * (i + 1)), 6))),
                quantity=Decimal(str(round(rng.uniform(0.1, 5), 4))),
            )
            for i in range(depth)
        ]
        asks = [
            OrderBookLevel(
                price=Decimal(str(round(mid * (1 + 0.0001 * (i + 1)), 6))),
                quantity=Decimal(str(round(rng.uniform(0.1, 5), 4))),
            )
            for i in range(depth)
        ]
        return OrderBook(symbol=symbol, bids=bids, asks=asks, last_update_id=1)

    async def fetch_ticker(self, symbol: str) -> Ticker:
        rng = random.Random(self._seed(symbol, "ticker") + self._anchor("1m"))
        last = self._price_base(symbol) * (1 + rng.uniform(-0.02, 0.02))
        return Ticker(
            symbol=symbol, last_price=Decimal(str(round(last, 6))),
            bid=Decimal(str(round(last * 0.9999, 6))),
            ask=Decimal(str(round(last * 1.0001, 6))),
            volume_24h=Decimal(str(round(rng.uniform(100, 5000), 2))),
            price_change_pct=Decimal(str(round(rng.uniform(-5, 5), 2))),
        )

    def subscribe(self, symbol: str, channels: Sequence[str]) -> AsyncIterator[MarketEvent]:
        return self._generate(symbol, list(channels))

    async def _generate(self, symbol: str, channels: list[str]) -> AsyncIterator[MarketEvent]:
        emitted = 0
        base = self._price_base(symbol)
        while self._max_events is None or emitted < self._max_events:
            if self._disconnect_after is not None and emitted == self._disconnect_after:
                # Signal a transient disconnect; the service-level generator can retry.
                raise MarketConnectionError("mock stream disconnected")
            await asyncio.sleep(self._emit_interval)
            for channel in channels:
                if channel == "ticker":
                    payload = {
                        "last_price": Decimal(str(round(base * (1 + 0.0001 * emitted), 6))),
                        "volume_24h": Decimal("1234.56"),
                    }
                    yield MarketEvent(type="ticker", symbol=symbol, exchange="mock", payload=payload)
                elif channel.startswith("kline") or channel == "candle":
                    yield MarketEvent(
                        type="candle", symbol=symbol, exchange="mock",
                        payload={
                            "open": base, "high": base, "low": base, "close": base,
                            "volume": Decimal("1"), "closed": True,
                        },
                    )
            emitted += 1


def build_adapter(settings: Settings, **kwargs: Any) -> Any:
    """Factory used by the service/API to select the configured adapter."""
    adapters = {"mock": MockAdapter, "binance": BinanceAdapter, "okx": OkxAdapter}
    try:
        adapter_cls = adapters[settings.adapter]
    except KeyError as exc:
        raise InvalidSymbolError(f"unknown adapter: {settings.adapter}") from exc
    return adapter_cls(settings, **kwargs)
