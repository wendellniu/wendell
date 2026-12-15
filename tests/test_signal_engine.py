from decimal import Decimal

from app.signals.engine import ProfessionalSignalEngine

from tests.conftest import make_candles


def test_engine_rejects_hold_when_data_insufficient():
    signal = ProfessionalSignalEngine().evaluate("BTCUSDT", {"1m": make_candles(5)})
    assert signal.direction == "hold"
    assert signal.confidence <= 0.1
    assert signal.decision_latency_ms < 100


def test_engine_outputs_direction_score_confidence_reasons():
    candles = {"1m": make_candles(60), "5m": make_candles(60), "15m": make_candles(60)}
    signal = ProfessionalSignalEngine().evaluate("BTCUSDT", candles)
    assert signal.direction in {"long", "short", "hold"}
    assert -1 <= signal.score <= 1
    assert 0 <= signal.confidence <= 1
    assert signal.reasons
    assert any(factor.name == "multi_timeframe_resonance" for factor in signal.factors)
    assert signal.decision_latency_ms < 100
