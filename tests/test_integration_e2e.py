from decimal import Decimal
from datetime import timedelta

from fastapi.testclient import TestClient

from app.main import app, engine
from app.trading.engine import RiskRejectedError
from tests.conftest import make_candles, make_signal


def reset_paper_engine() -> None:
    engine.positions.clear()
    engine.trades.clear()
    engine.risk_events.clear()
    engine.risk_config_events.clear()
    engine.decisions.clear()
    engine.latencies_ms.clear()
    engine.rtt_ms.clear()
    engine.balance = engine.initial_balance
    engine.realized_pnl = Decimal("0")
    engine.kill_switch = False


def test_simulated_trading_loop_is_visible_to_api():
    reset_paper_engine()
    entry_candles = make_candles(5)
    signal = make_signal()
    position = engine.open_position(
        "BTCUSDT", "long", signal, entry_candles, Decimal("50"), Decimal("1"), 25
    )

    with TestClient(app) as client:
        summary = client.get("/api/v1/account/summary")
        positions = client.get("/api/v1/auto/positions")
        status = client.get("/api/v1/risk/status")

        assert summary.status_code == 200
        assert positions.status_code == 200
        assert status.status_code == 200
        assert summary.json()["open_positions"] == 1
        assert any(item["position_id"] == position.position_id for item in positions.json())
        assert status.json()["total_exposure"] == str(position.notional)

        engine.close_position(
            position.position_id,
            make_candles(5, base_price=101),
            reason="paper e2e exit",
            exchange_rtt_ms=25,
        )

        trades = client.get("/api/v1/auto/trades")
        final_summary = client.get("/api/v1/account/summary")
        risk_events = client.get("/api/v1/risk/events")

        assert trades.status_code == 200
        assert final_summary.json()["open_positions"] == 0
        assert len(trades.json()) == 1
        assert trades.json()[0]["position_id"] == position.position_id


def test_stale_market_data_fails_closed_and_is_audited():
    reset_paper_engine()
    candles = make_candles(5)
    stale_candles = candles[:-1] + [
        candles[-1].model_copy(update={"open_time": candles[-1].open_time - timedelta(hours=1)})
    ]

    with TestClient(app) as client:
        try:
            engine.open_position(
                "BTCUSDT", "long", make_signal(), stale_candles, Decimal("50")
            )
        except RiskRejectedError:
            pass

        response = client.get("/api/v1/risk/events")
        assert response.status_code == 200
        assert any("stale" in (item["reason"] or "") for item in response.json())
