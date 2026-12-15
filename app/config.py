"""Typed settings loaded from environment variables.

Credentials and endpoints are injected through the environment (or secrets), never
hardcoded in source. See ``.env.example`` for the full list of variables.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache


def _get_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _get_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Runtime configuration for the market data module."""

    adapter: str = field(default_factory=lambda: os.getenv("MARKET_ADAPTER", "mock").lower())
    symbol: str = field(default_factory=lambda: os.getenv("MARKET_SYMBOL", "BTCUSDT"))
    interval: str = field(default_factory=lambda: os.getenv("MARKET_INTERVAL", "1m"))
    limit: int = field(default_factory=lambda: _get_int("MARKET_LIMIT", 500))

    request_timeout: float = field(default_factory=lambda: _get_float("MARKET_REQUEST_TIMEOUT", 10.0))
    max_retries: int = field(default_factory=lambda: _get_int("MARKET_MAX_RETRIES", 3))
    retry_backoff: float = field(default_factory=lambda: _get_float("MARKET_RETRY_BACKOFF", 0.25))

    rate_limit: float = field(default_factory=lambda: _get_float("MARKET_RATE_LIMIT", 8))
    rate_capacity: int = field(default_factory=lambda: _get_int("MARKET_RATE_CAPACITY", 16))

    ws_reconnect_base_delay: float = field(
        default_factory=lambda: _get_float("MARKET_WS_RECONNECT_BASE_DELAY", 0.5)
    )
    ws_reconnect_max_delay: float = field(
        default_factory=lambda: _get_float("MARKET_WS_RECONNECT_MAX_DELAY", 30.0)
    )
    ws_heartbeat: float = field(default_factory=lambda: _get_float("MARKET_WS_HEARTBEAT", 20.0))

    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", ""))
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", ""))


@lru_cache
def get_settings() -> Settings:
    return Settings()
