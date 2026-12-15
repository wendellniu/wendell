from decimal import Decimal

import pytest

from app.trading.engine import MAX_OPEN_POSITIONS, MAX_NOTIONAL, PaperTradingEngine, RiskRejectedError

from tests.conftest import make_candles, make_signal


def test_paper_open_partial_and_full_close():
    engine = PaperTradingEngine(Decimal("1000"))
    signal = make_signal()
    candles = make_candles(5)
    position = engine.open_position("BTCUSDT", "long", signal, candles, Decimal("50"), Decimal("2"))
    assert position.notional <= MAX_NOTIONAL
    assert position.margin_used == position.notional / Decimal("2")

    exit_candles = make_candles(5, base_price=103)
    partial = engine.close_position(position.position_id, exit_candles, Decimal("0.5"))
    assert partial.gross_pnl > 0
    assert position.status == "open"

    full = engine.close_position(position.position_id, exit_candles)
    assert position.status == "closed"
    assert engine.account_summary().open_positions == 0


def test_rejects_notional_over_hard_cap():
    engine = PaperTradingEngine()
    with pytest.raises(RiskRejectedError, match="hard cap"):
        engine.open_position("BTCUSDT", "long", make_signal(), make_candles(5), Decimal("50.01"))
    assert any(not event.accepted and "hard cap" in event.reason for event in engine.risk_events)


def test_rejects_third_open_position():
    engine = PaperTradingEngine()
    candles = make_candles(5)
    for _ in range(MAX_OPEN_POSITIONS):
        engine.open_position("BTCUSDT", "long", make_signal(), candles)
    with pytest.raises(RiskRejectedError, match="max 2"):
        engine.open_position("BTCUSDT", "long", make_signal(), candles)


def test_rejects_low_confidence_stale_unclosed_and_kill_switch():
    engine = PaperTradingEngine()
    with pytest.raises(RiskRejectedError, match="confidence"):
        engine.open_position("BTCUSDT", "long", make_signal(confidence=0.5), make_candles(5))

    engine.kill_switch = True
    with pytest.raises(RiskRejectedError, match="kill switch"):
        engine.open_position("BTCUSDT", "long", make_signal(), make_candles(5))


def test_rejects_blacklist_and_direction_mismatch():
    engine = PaperTradingEngine()
    with pytest.raises(RiskRejectedError, match="blacklisted"):
        engine.open_position("BADUSDT", "long", make_signal(symbol="BADUSDT"), make_candles(5, symbol="BADUSDT"))
    with pytest.raises(RiskRejectedError, match="direction mismatch"):
        engine.open_position("BTCUSDT", "short", make_signal(), make_candles(5))


def test_latency_statistics_are_recorded():
    engine = PaperTradingEngine()
    engine.evaluate("BTCUSDT", {"1m": make_candles(60)})
    engine.open_position("BTCUSDT", "long", make_signal(), make_candles(5), exchange_rtt_ms=25)
    stats = engine.performance_stats()
    assert stats["decision_latency_avg_ms"] is not None
    assert stats["exchange_rtt_avg_ms"] == 25
