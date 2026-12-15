from collections import deque
import statistics

from .market_data import BinanceFuturesClient, MarketSnapshot


class MarketPrefilter:
    def __init__(
        self,
        client: BinanceFuturesClient,
        min_quote_volume: float = 10_000_000.0,
        min_depth_usd: float = 25_000.0,
        max_abs_change_percent: float = 12.0,
    ) -> None:
        self.client = client
        self.min_quote_volume = min_quote_volume
        self.min_depth_usd = min_depth_usd
        self.max_abs_change_percent = max_abs_change_percent

    async def scan(self, limit: int = 100) -> list[MarketSnapshot]:
        snapshots = await self.client.get_market_snapshots(limit=limit)
        volume_filtered = [item for item in snapshots if item.quote_volume_24h >= self.min_quote_volume]
        candidates = volume_filtered[:limit]
        for snapshot in candidates:
            try:
                snapshot.open_interest = await self.client.get_open_interest(snapshot.symbol)
                snapshot.depth_bid_usd, snapshot.depth_ask_usd, snapshot.depth_imbalance = await self._depth(snapshot.symbol)
                await self._load_periods(snapshot)
                snapshot.anomaly = abs(snapshot.price_change_percent) >= self.max_abs_change_percent
                if snapshot.anomaly:
                    snapshot.anomaly_reasons.append(f"24h move {snapshot.price_change_percent:.2f}%")
            except Exception:
                continue
        qualified = [item for item in candidates if self._is_liquid(item)]
        return qualified[:limit]

    async def _depth(self, symbol: str) -> tuple[float, float, float | None]:
        depth = await self.client.get_order_book_depth(symbol)
        return float(depth["bid_usd"] or 0), float(depth["ask_usd"] or 0), depth["imbalance"]

    async def _load_periods(self, snapshot: MarketSnapshot) -> None:
        closes_5m = await self._closes(snapshot.symbol, "5m")
        closes_15m = await self._closes(snapshot.symbol, "15m")
        closes_1h = await self._closes(snapshot.symbol, "1h")
        snapshot.momentum_5m = self._momentum(closes_5m)
        snapshot.momentum_15m = self._momentum(closes_15m)
        snapshot.momentum_1h = self._momentum(closes_1h)
        if len(closes_15m) >= 3:
            returns = [(closes_15m[index] - closes_15m[index - 1]) / closes_15m[index - 1] * 100 for index in range(1, len(closes_15m))]
            snapshot.volatility_15m = statistics.stdev(returns)
        if len(closes_1h) >= 20:
            snapshot.trend_up = closes_1h[-1] > statistics.mean(closes_1h[-20:])

    async def _closes(self, symbol: str, interval: str) -> list[float]:
        candles = await self.client.get_klines(symbol, interval, 50)
        return [float(row["close"]) for row in candles]

    @staticmethod
    def _momentum(closes: list[float]) -> float | None:
        if len(closes) < 2:
            return None
        return (closes[-1] - closes[-2]) / closes[-2] * 100

    def _is_liquid(self, snapshot: MarketSnapshot) -> bool:
        total_depth = (snapshot.depth_bid_usd or 0) + (snapshot.depth_ask_usd or 0)
        return total_depth >= self.min_depth_usd
