from __future__ import annotations

import pytest

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.config import Settings
from app.domain.models import Candle, ProfessionalSignal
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
def make_candles(count: int, *, base_price: float = 100.0, step: float = 0.5, symbol: str = "BTCUSDT") -> list[Candle]:
    now = datetime.now(timezone.utc)
    return [
        Candle(
            symbol=symbol,
            interval="1m",
            open_time=now - timedelta(minutes=count - index),
            open=Decimal(str(base_price + index * step)),
            high=Decimal(str(base_price + index * step + step)),
            low=Decimal(str(base_price + index * step - step)),
            close=Decimal(str(base_price + (index + 1) * step)),
            volume=Decimal(str(100 + (50 if index == count - 1 else 0))),
            closed=True,
        )
        for index in range(count)
    ]


def make_signal(direction="long", confidence=0.9, recommended=Decimal("50"), symbol="BTCUSDT") -> ProfessionalSignal:
    from app.domain.models import Factor

    return ProfessionalSignal(
        symbol=symbol,
        direction=direction,
        score=0.8,
        confidence=confidence,
        recommended_amount=recommended,
        reasons=["test signal"],
        factors=[Factor("test", 0.8, 1.0, "synthetic")],
    )


@pytest.fixture
def adapter(settings: Settings) -> MockAdapter:
    return MockAdapter(settings, anchor_ms=ANCHOR_MS, emit_interval=0)


@pytest.fixture
def service(settings: Settings, adapter: MockAdapter) -> MarketDataService:
    return MarketDataService(adapter, InMemoryCandleRepository(), InMemorySnapshotStore())


@pytest.fixture
def uptrend_candles() -> list[Candle]:
    return make_candles(60)


@pytest.fixture
def long_signal() -> ProfessionalSignal:
    return make_signal()
