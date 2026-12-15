import json
import re
import time
from collections import deque
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError


class LLMDecision(BaseModel):
    symbol: str
    action: Literal["long", "short", "close", "partial_close", "hold"]
    notional_usd: float = Field(default=0, ge=0)
    leverage: float = Field(default=1, ge=1, le=3)
    confidence: float = Field(ge=0, le=1)
    reason: str
    invalidation: str
    take_profit_percent: float | None = Field(default=None, gt=0)
    stop_loss_percent: float | None = Field(default=None, gt=0)


class LLMClient:
    def __init__(self, provider: str, model: str, api_base_url: str, api_key: str) -> None:
        self.provider = provider
        self.model = model
        self.api_base_url = api_base_url.rstrip("/")
        self.api_key = api_key

    async def complete(self, prompt: str, timeout: float = 30.0) -> str:
        if self.provider == "anthropic":
            headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
            payload = {
                "model": self.model,
                "max_tokens": 1024,
                "messages": [{"role": "user", "content": prompt}],
            }
            endpoint = f"{self.api_base_url}/v1/messages"
        else:
            headers = {"Authorization": f"Bearer {self.api_key}"}
            payload = {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
            }
            endpoint = f"{self.api_base_url}/chat/completions"
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(endpoint, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
        if self.provider == "anthropic":
            return data["content"][0]["text"]
        return data["choices"][0]["message"]["content"]

    async def decide(self, prompt: str) -> LLMDecision:
        content = await self.complete(prompt)
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            raise ValueError("LLM response did not contain a JSON object")
        try:
            return LLMDecision.model_validate_json(match.group(0))
        except ValidationError as error:
            raise ValueError(f"LLM decision schema validation failed: {error}") from error


class DecisionJournal:
    def __init__(self) -> None:
        self._items: deque[dict[str, Any]] = deque(maxlen=200)

    def add(self, item: dict[str, Any]) -> None:
        self._items.appendleft({**item, "created_at": time.time()})

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        return list(self._items)[:limit]
