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
    def __init__(
        self,
        provider: str,
        model: str,
        api_base_url: str,
        api_key: str,
        timeout_ms: int = 30_000,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        reasoning_max_tokens: int = 2048,
        response_parse_strategy: str = "json_extract",
    ) -> None:
        self.provider = provider
        self.model = model
        self.api_base_url = api_base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_ms = timeout_ms
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.reasoning_max_tokens = reasoning_max_tokens
        self.response_parse_strategy = response_parse_strategy

    async def complete(self, prompt: str, timeout: float = 30.0) -> str:
        if self.provider == "anthropic":
            headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
            payload = {
                "model": self.model,
                "max_tokens": self.max_tokens,
                "temperature": self.temperature,
                "messages": [{"role": "user", "content": prompt}],
            }
            endpoint = f"{self.api_base_url}/v1/messages"
        elif self.provider == "azure_openai":
            headers = {"api-key": self.api_key}
            payload = {
                "messages": [{"role": "user", "content": prompt}],
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
                "response_format": {"type": "json_object"},
            }
            if "/openai/deployments/" in self.api_base_url:
                endpoint = f"{self.api_base_url}/chat/completions"
            else:
                endpoint = f"{self.api_base_url}/openai/deployments/{self.model}/chat/completions"
            endpoint = f"{endpoint}?api-version=2024-02-01"
        else:
            headers = {"Authorization": f"Bearer {self.api_key}"}
            payload = {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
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
        content = await self.complete(prompt, timeout=self.timeout_ms / 1000)
        if self.response_parse_strategy == "strict_json":
            candidate = content
        elif self.response_parse_strategy == "reasoning_content":
            match = re.search(r"<decision>\s*(\{.*\})\s*</decision>", content, re.DOTALL) or re.search(r"\{.*\}", content, re.DOTALL)
            if not match:
                raise ValueError("reasoning response did not contain a decision JSON object")
            candidate = match.group(1)
        else:
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if not match:
                raise ValueError("LLM response did not contain a JSON object")
            candidate = match.group(0)
        try:
            return LLMDecision.model_validate_json(candidate)
        except ValidationError as error:
            raise ValueError(f"LLM decision schema validation failed: {error}") from error


class DecisionJournal:
    def __init__(self) -> None:
        self._items: deque[dict[str, Any]] = deque(maxlen=200)

    def add(self, item: dict[str, Any]) -> None:
        self._items.appendleft({**item, "created_at": time.time()})

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        return list(self._items)[:limit]
