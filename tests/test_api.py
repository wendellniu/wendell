import pytest
from fastapi.testclient import TestClient

from app.api import api_router, get_state
from app.main import app
from app.market_data import MarketSnapshot
from app.llm import LLMDecision


def snapshot(symbol: str) -> MarketSnapshot:
    return MarketSnapshot(
        symbol=symbol,
        last_price=100,
        quote_volume_24h=20_000_000,
        price_change_percent=1,
        funding_rate=0.0001,
        momentum_15m=0.2,
        volatility_15m=0.1,
        trend_up=True,
    )


def test_health_and_paper_order_risk_rejection():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok", "environment": "development"}
        response = client.post("/paper/api/v1/auto/orders", json={
            "symbol": "BTCUSDT",
            "side": "long",
            "notional": 50.01,
            "leverage": 1,
            "candles": [{"symbol": "BTCUSDT", "close": "100"}],
        })
        assert response.status_code == 403
        assert "cap" in response.json()["detail"]["reason"]


def test_auto_scan_rejects_invalid_llm_decision(monkeypatch):
    current = get_state()
    current.llm_configured = True
    monkeypatch.setattr(current.llm, "api_key", "test-key")
    current.auto.status.enabled = False
    current.auto.llm = current.llm
    async def fake_contracts():
        return []
    async def fake_scan(limit=100):
        return [snapshot("NEWUSDT")]
    async def fake_decide(prompt):
        raise ValueError("LLM decision schema validation failed")
    monkeypatch.setattr(current.prefilter, "scan", fake_scan)
    monkeypatch.setattr(current.llm, "decide", fake_decide)
    monkeypatch.setattr(current.client, "get_usdt_contracts", fake_contracts)
    with TestClient(app) as client:
        response = client.post("/api/v1/auto/scan")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "invalid_llm_output"
    assert payload["candidates"][0]["symbol"] == "NEWUSDT"
    assert payload["decisions"] == []
    assert payload["rejected"][0]["error"].startswith("LLM decision schema")


def test_auto_scan_executes_valid_paper_decision(monkeypatch):
    current = get_state()
    monkeypatch.setattr(current.llm, "api_key", "test-key")
    current.auto.status.enabled = False
    current.auto.llm = current.llm
    async def fake_contracts():
        return []
    async def fake_scan(limit=100):
        return [snapshot("NEWUSDT")]
    async def fake_decide(prompt):
        return LLMDecision(symbol="NEWUSDT", action="long", notional_usd=50, leverage=1, confidence=0.9, reason="ok", invalidation="drop")
    async def fake_klines(symbol, interval="15m", limit=180):
        return [{"symbol": symbol, "close": "98"}, {"symbol": symbol, "close": "99"}, {"symbol": symbol, "close": "100"}]
    monkeypatch.setattr(current.client, "get_usdt_contracts", fake_contracts)
    monkeypatch.setattr(current.prefilter, "scan", fake_scan)
    monkeypatch.setattr(current.llm, "decide", fake_decide)
    monkeypatch.setattr(current.client, "get_klines", fake_klines)
    with TestClient(app) as client:
        response = client.post("/api/v1/auto/scan")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["decisions"][0]["action"] == "long"
    assert payload["executions"][0]["accepted"] is True
