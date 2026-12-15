from app.market_data import BinanceFuturesClient, FutureContract, RateLimiter, MarketSnapshot
from app.analysis import MarketPrefilter


async def test_dynamic_universe_uses_exchange_info(monkeypatch):
    client = BinanceFuturesClient("https://test", RateLimiter(10))
    async def fake_get(path: str, params=None):
        assert path == "/fapi/v1/exchangeInfo"
        return {"symbols": [
            {"symbol": "NEWUSDT", "status": "TRADING", "quoteAsset": "USDT", "pricePrecision": 2, "quantityPrecision": 3},
            {"symbol": "OLDUSDT", "status": "SETTLING", "quoteAsset": "USDT", "pricePrecision": 2, "quantityPrecision": 3},
            {"symbol": "BTCUSDC", "status": "TRADING", "quoteAsset": "USDC", "pricePrecision": 2, "quantityPrecision": 3},
        ]}
    monkeypatch.setattr(client, "_get", fake_get)
    contracts = await client.get_usdt_contracts()
    assert contracts == [FutureContract(symbol="NEWUSDT", status="TRADING", price_precision=2, quantity_precision=3, quote_asset="USDT")]


async def test_prefilter_requires_depth_and_enriches_context(monkeypatch):
    client = BinanceFuturesClient("https://test", RateLimiter(10))
    async def fake_get(path: str, params=None):
        if path == "/fapi/v1/exchangeInfo":
            return {"symbols": [{"symbol": "NEWUSDT", "status": "TRADING", "quoteAsset": "USDT", "pricePrecision": 2, "quantityPrecision": 3}]}
        if path == "/fapi/v1/ticker/24hr":
            return [{"symbol": "NEWUSDT", "lastPrice": "100", "quoteVolume": "20000000", "priceChangePercent": "13"}]
        if path == "/fapi/v1/premiumIndex":
            return [{"symbol": "NEWUSDT", "lastFundingRate": "0.0001"}]
        if path == "/fapi/v1/openInterest":
            return {"openInterest": "123"}
        if path == "/fapi/v1/depth":
            return {"bids": [["99", "2000"]], "asks": [["101", "2000"]]}
        if params and params.get("interval") == "5m":
            return [[0, "99", "100", "98", "100", "1", 0, "100", 1, "0", "0"]]
        return [[0, "98", "100", "98", "100", "1", 0, "100", 1, "0", "0"]]
    monkeypatch.setattr(client, "_get", fake_get)
    prefilter = MarketPrefilter(client)
    snapshots = await prefilter.scan(limit=1)
    assert snapshots
    assert snapshots[0].open_interest == 123
    assert snapshots[0].depth_bid_usd == 198000.0
    assert snapshots[0].depth_ask_usd == 202000.0
    assert snapshots[0].anomaly


async def test_low_depth_is_filtered(monkeypatch):
    client = BinanceFuturesClient("https://test", RateLimiter(10))
    async def fake_get(path: str, params=None):
        if path == "/fapi/v1/exchangeInfo":
            return {"symbols": [{"symbol": "NEWUSDT", "status": "TRADING", "quoteAsset": "USDT", "pricePrecision": 2, "quantityPrecision": 3}]}
        if path == "/fapi/v1/ticker/24hr":
            return [{"symbol": "NEWUSDT", "lastPrice": "100", "quoteVolume": "20000000", "priceChangePercent": "1"}]
        if path == "/fapi/v1/premiumIndex":
            return []
        if path == "/fapi/v1/openInterest":
            return {"openInterest": "1"}
        return {"bids": [["99", "0.1"]], "asks": [["101", "0.1"]]}
    monkeypatch.setattr(client, "_get", fake_get)
    snapshots = await MarketPrefilter(client).scan(limit=1)
    assert snapshots == []


async def test_market_client_circuit_breaker(monkeypatch):
    import asyncio
    import httpx
    client = BinanceFuturesClient("https://test", RateLimiter(10), failure_threshold=2, cooldown_seconds=60)
    class BrokenResponse:
        status_code = 500
        headers = {}
        def raise_for_status(self):
            raise httpx.HTTPStatusError("error", request=httpx.Request("GET", "https://test"), response=httpx.Response(500))
    async def broken_get(*args, **kwargs):
        return BrokenResponse()
    monkeypatch.setattr(client._client, "get", broken_get)
    for _ in range(2):
        try:
            await client.get_open_interest("BTCUSDT")
        except httpx.HTTPStatusError:
            pass
    try:
        await client.get_open_interest("BTCUSDT")
        raise AssertionError("circuit breaker did not open")
    except Exception as error:
        assert "circuit breaker is open" in str(error)
