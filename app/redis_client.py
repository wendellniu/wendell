"""Managed async Redis client lifecycle.

Only instantiated when ``REDIS_URL`` is configured.
"""
from __future__ import annotations

import redis.asyncio as aioredis


class RedisManager:
    def __init__(self, url: str) -> None:
        self._client = aioredis.from_url(url, decode_responses=True)

    @property
    def client(self) -> aioredis.Redis:
        return self._client

    async def ping(self) -> bool:
        return bool(await self._client.ping())

    async def close(self) -> None:
        await self._client.aclose()
