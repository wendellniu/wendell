from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


def test_health(client: TestClient) -> None:
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert set(health["modules"]) == {"market", "strategy", "backtest", "paper_trading"}


def test_candle_endpoints(client: TestClient) -> None:
    pulled = client.get("/api/v1/market/candles", params={"limit": 5}).json()
    assert pulled["count"] == 5
    assert len(pulled["candles"][0]) > 0

    stored = client.get("/api/v1/market/candles/stored", params={"limit": 5}).json()
    assert stored["candles"] == pulled["candles"]

    snapshot = client.get(
        "/api/v1/market/snapshot", params={"kind": "candle:1m"}
    ).json()
    assert snapshot["data"]["close"] == pulled["candles"][-1]["close"]


def test_ticker_orderbook_trades(client: TestClient) -> None:
    ticker = client.get("/api/v1/market/ticker").json()
    assert float(ticker["last_price"]) > 0
    assert client.get("/api/v1/market/snapshot", params={"kind": "ticker"}).status_code == 200

    book = client.get("/api/v1/market/orderbook", params={"depth": 3}).json()
    assert len(book["bids"]) == len(book["asks"]) == 3

    trades = client.get("/api/v1/market/trades", params={"limit": 2}).json()
    assert trades["count"] == 2
