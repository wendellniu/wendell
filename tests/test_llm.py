from app.llm import LLMClient
import json


async def test_invalid_llm_json_is_rejected(monkeypatch):
    client = LLMClient("openai_compatible", "test-model", "https://llm.test/v1", "key")
    async def fake_complete(prompt: str, **kwargs: object) -> str:
        return "not json"
    monkeypatch.setattr(client, "complete", fake_complete)
    try:
        await client.decide("prompt")
        raise AssertionError("invalid JSON accepted")
    except ValueError as error:
        assert "JSON object" in str(error)


async def test_valid_llm_decision_is_validated(monkeypatch):
    client = LLMClient("openai_compatible", "test-model", "https://llm.test/v1", "key")
    payload = {
        "symbol": "BTCUSDT", "action": "long", "notional_usd": 50, "leverage": 3,
        "confidence": 0.8, "reason": "trend and liquidity", "invalidation": "close below support"
    }
    async def fake_complete(prompt: str, **kwargs: object) -> str:
        return f"```json\n{json.dumps(payload)}\n```"
    monkeypatch.setattr(client, "complete", fake_complete)
    decision = await client.decide("prompt")
    assert decision.action == "long"
    assert decision.leverage == 3
