from app.paper import PaperEngine, PaperOrderRequest
from app.risk import AutoRiskController
from app.llm import LLMDecision


def candles(price: str = "100", symbol: str = "BTCUSDT"):
    return [
        {"symbol": symbol, "close": "98"},
        {"symbol": symbol, "close": "99"},
        {"symbol": symbol, "close": price},
    ]


def request(**overrides):
    values = {"symbol": "BTCUSDT", "side": "long", "notional": 50, "leverage": 1, "candles": candles()}
    values.update(overrides)
    return PaperOrderRequest.model_validate(values)


def test_paper_open_partial_and_full_close():
    engine = PaperEngine(10_000, 50, 2, 3)
    result = engine.execute(request())
    assert result["position"].status == "open"
    partial = engine.execute(request(side="partial_close", notional=25, fraction=0.5))
    assert partial["position"].status == "open"
    closed = engine.execute(request(side="close"))
    assert closed["position"].status == "closed"


def test_paper_risk_rejects_over_cap_and_max_positions():
    engine = PaperEngine(10_000, 50, 1, 3)
    try:
        engine.execute(request(notional=50.01))
        raise AssertionError("over-cap order accepted")
    except ValueError as error:
        assert "cap" in str(error)
    engine.execute(request())
    try:
        engine.execute(request(symbol="ETHUSDT", candles=candles(symbol="ETHUSDT")))
        raise AssertionError("third position accepted")
    except ValueError as error:
        assert "maximum" in str(error)


def test_paper_idempotent_replay_and_conflict():
    engine = PaperEngine(10_000, 50, 2, 3)
    first = engine.execute(request(request_id="same"))
    replay = engine.execute(request(request_id="same"))
    assert first == replay
    try:
        engine.execute(request(request_id="same", notional=49))
        raise AssertionError("conflicting request accepted")
    except ValueError as error:
        assert "duplicate" in str(error)


def test_auto_risk_rejects_blocked_symbols_and_position_limits():
    engine = PaperEngine(10_000, 50, 1, 3)
    controller = AutoRiskController(type("Settings", (), {
        "kill_switch_enabled": False,
        "daily_loss_limit_usd": 100,
        "symbol_whitelist": "",
        "symbol_blacklist": "BADUSDT",
        "max_auto_positions": 1,
        "max_auto_notional_usd": 50,
        "max_auto_leverage": 3,
    })(), engine.state)

    blocked = controller.evaluate(LLMDecision(
        symbol="BADUSDT", action="long", notional_usd=50, leverage=1, confidence=0.9, reason="ok", invalidation="drop"
    ), "blocked")
    assert not blocked.accepted

    first = controller.evaluate(LLMDecision(
        symbol="BTCUSDT", action="long", notional_usd=50, leverage=1, confidence=0.9, reason="ok", invalidation="drop"
    ), "first")
    assert first.accepted
    engine.execute(PaperOrderRequest.model_validate({**first.request, "candles": candles()}))
    second = controller.evaluate(LLMDecision(
        symbol="ETHUSDT", action="long", notional_usd=50, leverage=1, confidence=0.9, reason="ok", invalidation="drop"
    ), "second")
    assert not second.accepted
    assert "maximum" in second.reason
