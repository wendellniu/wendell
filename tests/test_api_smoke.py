from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app

from tests.conftest import make_candles


def candle_payload(candle):
    return {
        "symbol": candle.symbol,
        "interval": candle.interval,
        "open_time": candle.open_time.isoformat(),
        "open": str(candle.open),
        "high": str(candle.high),
        "low": str(candle.low),
        "close": str(candle.close),
        "volume": str(candle.volume),
        "closed": candle.closed,
    }


def test_paper_api_evaluate_account_and_risk():
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auto/evaluate",
            json={"symbol": "BTCUSDT", "candles_by_interval": {"1m": [candle_payload(item) for item in make_candles(60)]}},
        )
        assert response.status_code == 200
        assert response.json()["direction"] in {"long", "short", "hold"}

        response = client.post("/api/v1/risk/kill-switch", json={"enabled": True})
        assert response.json() == {"kill_switch": True}
        response = client.post(
            "/api/v1/auto/orders",
            json={
                "symbol": "BTCUSDT",
                "side": "long",
                "notional": "50",
                "candles": [candle_payload(item) for item in make_candles(5)],
            },
        )
        assert response.status_code == 422
        assert response.json()["detail"]["reason"] == "kill switch enabled"

        assert client.get("/api/v1/account/summary").status_code == 200
        assert client.get("/api/v1/auto/positions").status_code == 200
        assert client.get("/api/v1/risk/events").status_code == 200
        assert client.get("/api/v1/risk/config").json()["max_notional"] == "50"
        assert client.post(
            "/api/v1/risk/config",
            json={"max_position_concentration": "0.4"},
        ).json()["max_position_concentration"] == "0.4"
        assert client.get("/api/v1/risk/config/history").json()[-1]["accepted"] is True
        assert client.get("/api/v1/risk/status").status_code == 200
        assert client.get("/api/v1/metrics/latency").json()["decision_latency_avg_ms"] is not None
