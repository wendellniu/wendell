import pytest

from app.analysis import MarketPrefilter
from app.llm import LLMClient, LLMDecision
from app.market_data import BinanceFuturesClient, MarketSnapshot, RateLimiter
from app.paper import PaperEngine
from app.risk import AutoRiskController
from app.settings import Settings
from app.trading import AutoTradingService


def candles(symbol: str):
    return [
        {"symbol": symbol, "close": "98"},
        {"symbol": symbol, "close": "99"},
        {"symbol": symbol, "close": "100"},
    ]


async def test_auto_open_partial_close_and_full_close(monkeypatch):
    settings = Settings(
        auto_trading_enabled=True,
        llm_api_key="test-key",
        daily_loss_limit_usd=100,
        symbol_blacklist="",
        symbol_whitelist="",
    )
    client = BinanceFuturesClient("https://test", RateLimiter(10))
    snapshot = MarketSnapshot(
        symbol="NEWUSDT",
        last_price=100,
        quote_volume_24h=20_000_000,
        price_change_percent=1,
        funding_rate=0.0001,
        momentum_5m=0.1,
        momentum_15m=0.2,
        momentum_1h=0.3,
        volatility_15m=0.1,
        trend_up=True,
        depth_bid_usd=100_000,
        depth_ask_usd=100_000,
        depth_imbalance=0,
    )
    prefilter = MarketPrefilter(client)
    paper = PaperEngine(10_000, 50, 2, 3)
    risk = AutoRiskController(settings, paper.state)
    service = AutoTradingService(settings, client, prefilter, LLMClient("openai", "model", "https://llm", "test-key"), paper, risk)

    async def fake_contracts():
        return [object()]
    async def fake_scan(limit=100):
        return [snapshot]
    async def fake_klines(symbol, interval="15m", limit=180):
        return candles(symbol)

    decisions = [
        LLMDecision(symbol="NEWUSDT", action="long", notional_usd=50, leverage=1, confidence=0.9, reason="open", invalidation="break"),
        LLMDecision(symbol="NEWUSDT", action="partial_close", notional_usd=25, leverage=1, confidence=0.8, reason="partial", invalidation="break"),
        LLMDecision(symbol="NEWUSDT", action="close", notional_usd=0, leverage=1, confidence=0.8, reason="exit", invalidation="none"),
    ]
    decision_index = 0
    async def fake_decide(prompt):
        nonlocal decision_index
        decision = decisions[decision_index]
        decision_index += 1
        return decision

    monkeypatch.setattr(client, "get_usdt_contracts", fake_contracts)
    monkeypatch.setattr(prefilter, "scan", fake_scan)
    monkeypatch.setattr(client, "get_klines", fake_klines)
    monkeypatch.setattr(service.llm, "decide", fake_decide)

    opened = await service.scan_once(1, 1)
    partial = await service.scan_once(1, 1)
    assert paper.summary().open_positions == 1
    closed = await service.scan_once(1, 1)

    assert opened["executions"][0]["accepted"] is True
    assert partial["executions"][0]["accepted"] is True
    assert closed["executions"][0]["accepted"] is True
    assert paper.summary().open_positions == 0
    assert service.status.progress == "completed"
