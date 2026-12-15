from __future__ import annotations

import pytest

from app.config import Settings
from app.market.adapter import MockAdapter
from app.market.cache import InMemorySnapshotStore
from app.market.repository import InMemoryCandleRepository
from app.market.service import MarketDataService

ANCHOR_MS = 1_700_000_000_000  # fixed bucket keeps generated data deterministic


@pytest.fixture
def settings() -> Settings:
    return Settings(
        adapter="mock", symbol="BTCUSDT", interval="1m", limit=20,
        max_retries=2, retry_backoff=0.01, rate_limit=100, rate_capacity=200,
        ws_reconnect_base_delay=0.01, ws_reconnect_max_delay=0.05,
    )


@pytest.fixture
def adapter(settings: Settings) -> MockAdapter:
    return MockAdapter(settings, anchor_ms=ANCHOR_MS, emit_interval=0)


@pytest.fixture
def service(settings: Settings, adapter: MockAdapter) -> MarketDataService:
    return MarketDataService(adapter, InMemoryCandleRepository(), InMemorySnapshotStore())
