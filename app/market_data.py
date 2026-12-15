import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import httpx


class MarketDataError(RuntimeError):
    pass


class CircuitBreakerOpen(MarketDataError):
    pass


class RateLimiter:
    def __init__(self, requests_per_minute: int) -> None:
        self._events: deque[float] = __import__("collections").deque()
        self.requests_per_minute = requests_per_minute

    def configure(self, requests_per_minute: int) -> None:
        self.requests_per_minute = requests_per_minute

    async def acquire(self) -> None:
        now = time.monotonic()
        while self._events and self._events[0] <= now - 60:
            self._events.popleft()
        if len(self._events) >= self.requests_per_minute:
            delay = 60 - (now - self._events[0])
            await asyncio.sleep(max(delay, 0))
            now = time.monotonic()
            while self._events and self._events[0] <= now - 60:
                self._events.popleft()
        self._events.append(time.monotonic())


@dataclass(slots=True)
class FutureContract:
    symbol: str
    status: str
    price_precision: int
    quantity_precision: int
    quote_asset: str


@dataclass(slots=True)
class MarketSnapshot:
    symbol: str
    last_price: float
    quote_volume_24h: float
    price_change_percent: float
    funding_rate: float
    open_interest: float | None = None
    momentum_15m: float | None = None
    volatility_15m: float | None = None
    trend_up: bool | None = None
    momentum_5m: float | None = None
    momentum_1h: float | None = None
    depth_bid_usd: float | None = None
    depth_ask_usd: float | None = None
    depth_imbalance: float | None = None
    anomaly: bool = False
    anomaly_reasons: list[str] = field(default_factory=list)


class BinanceFuturesClient:
    def __init__(
        self,
        base_url: str,
        rate_limiter: RateLimiter,
        timeout: float = 10.0,
        failure_threshold: int = 5,
        cooldown_seconds: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.rate_limiter = rate_limiter
        self._client = httpx.AsyncClient(timeout=timeout)
        self._symbol_cache: tuple[float, list[FutureContract]] | None = None
        self._klines_cache: dict[tuple[str, str, int], tuple[float, list[dict[str, Any]]]] = {}
        self._failure_count = 0
        self._breaker_opened_at: float | None = None
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds

    def configure(
        self,
        base_url: str,
        rate_limit_per_minute: int,
        request_coalescing_enabled: bool,
        backoff_strategy: str,
        base_backoff_ms: int,
        max_backoff_ms: int,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.rate_limiter.configure(rate_limit_per_minute)
        self.request_coalescing_enabled = request_coalescing_enabled
        self.backoff_strategy = backoff_strategy
        self.base_backoff_ms = base_backoff_ms
        self.max_backoff_ms = max_backoff_ms

    async def close(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        now = time.monotonic()
        if self._breaker_opened_at is not None:
            if now - self._breaker_opened_at >= self.cooldown_seconds:
                self._breaker_opened_at = None
                self._failure_count = 0
            else:
                raise CircuitBreakerOpen(f"market data circuit breaker is open for {self.cooldown_seconds:g}s")
        await self.rate_limiter.acquire()
        try:
            response = await self._client.get(f"{self.base_url}{path}", params=params)
            if response.status_code == 429:
                retry_after = float(response.headers.get("Retry-After", "1"))
                await asyncio.sleep(min(retry_after, 10.0))
                response = await self._client.get(f"{self.base_url}{path}", params=params)
            response.raise_for_status()
            self._failure_count = 0
            self._breaker_opened_at = None
            return response.json()
        except Exception:
            self._failure_count += 1
            if self._failure_count >= self.failure_threshold:
                self._breaker_opened_at = time.monotonic()
            raise

    async def get_open_interest(self, symbol: str) -> float | None:
        payload = await self._get("/fapi/v1/openInterest", {"symbol": symbol})
        return float(payload["openInterest"])

    async def get_order_book_depth(self, symbol: str) -> dict[str, float | None]:
        payload = await self._get("/fapi/v1/depth", {"symbol": symbol, "limit": 5})
        bid_price = float(payload["bids"][0][0])
        ask_price = float(payload["asks"][0][0])
        bid_quantity = sum(float(row[1]) for row in payload["bids"])
        ask_quantity = sum(float(row[1]) for row in payload["asks"])
        bid_usd = bid_price * bid_quantity
        ask_usd = ask_price * ask_quantity
        total = bid_usd + ask_usd
        return {
            "bid_usd": bid_usd,
            "ask_usd": ask_usd,
            "imbalance": (bid_usd - ask_usd) / total if total else None,
        }

    async def get_usdt_contracts(self, max_age_seconds: float = 300) -> list[FutureContract]:
        now = time.monotonic()
        if self._symbol_cache and now - self._symbol_cache[0] < max_age_seconds:
            return self._symbol_cache[1]
        payload = await self._get("/fapi/v1/exchangeInfo")
        contracts = []
        for item in payload.get("symbols", []):
            if item.get("quoteAsset") != "USDT":
                continue
            if item.get("status") != "TRADING":
                continue
            contracts.append(FutureContract(
                symbol=item["symbol"],
                status=item["status"],
                price_precision=int(item.get("pricePrecision", 2)),
                quantity_precision=int(item.get("quantityPrecision", 3)),
                quote_asset=item["quoteAsset"],
            ))
        contracts.sort(key=lambda item: item.symbol)
        self._symbol_cache = (now, contracts)
        return contracts

    async def get_klines(self, symbol: str, interval: str = "15m", limit: int = 180) -> list[dict[str, Any]]:
        cache_key = (symbol.upper(), interval, limit)
        cached = self._klines_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 5.0:
            return cached[1]

        payload = await self._get("/fapi/v1/klines", {
            "symbol": symbol,
            "interval": interval,
            "limit": limit,
        })
        klines = [
            {
                "symbol": symbol,
                "interval": interval,
                "open_time": str(int(row[0])),
                "open": str(row[1]),
                "high": str(row[2]),
                "low": str(row[3]),
                "close": str(row[4]),
                "volume": str(row[5]),
                "quote_volume": str(row[7]),
                "trades": int(row[8]),
                "taker_buy_volume": str(row[9]),
                "taker_buy_quote_volume": str(row[10]),
                "closed": True,
            }
            for row in payload
        ]
        self._klines_cache[cache_key] = (time.monotonic(), klines)
        if len(self._klines_cache) > 100:
            self._klines_cache.clear()
        return klines

    async def get_market_snapshots(self, limit: int = 100) -> list[MarketSnapshot]:
        contracts = await self.get_usdt_contracts()
        valid = {contract.symbol for contract in contracts}
        tickers = await self._get("/fapi/v1/ticker/24hr")
        premiums = {row["symbol"]: float(row.get("lastFundingRate", 0)) for row in await self._get("/fapi/v1/premiumIndex")}
        snapshots = []
        for row in tickers:
            symbol = row.get("symbol")
            if symbol not in valid:
                continue
            try:
                snapshot = MarketSnapshot(
                    symbol=symbol,
                    last_price=float(row.get("lastPrice", 0)),
                    quote_volume_24h=float(row.get("quoteVolume", 0)),
                    price_change_percent=float(row.get("priceChangePercent", 0)),
                    funding_rate=premiums.get(symbol, 0.0),
                )
            except (TypeError, ValueError):
                continue
            snapshots.append(snapshot)
        snapshots.sort(key=lambda item: item.quote_volume_24h, reverse=True)
        return snapshots[:limit]
