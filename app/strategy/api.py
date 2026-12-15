"""Optional FastAPI management router for the strategy engine.

Mount with ``app.include_router(create_router(engine), prefix="/api/v1")``.
The engine itself is framework-agnostic; this module only adapts it to HTTP.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.domain.models import Candle
from app.strategy.engine import StrategyEngine
from app.strategy.types import StrategyConfig, StrategyInput, utc_now

default_engine = StrategyEngine()


class CandleRequest(BaseModel):
    symbol: str
    interval: str = "1m"
    open_time: str | None = None
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    closed: bool = True


class CreateRequest(BaseModel):
    name: str
    enabled: bool = True
    params: dict[str, Any] = Field(default_factory=dict)
    interval: str = "1m"
    symbols: list[str] = Field(default_factory=list)


class ConfigRequest(BaseModel):
    enabled: bool | None = None
    params: dict[str, Any] | None = None
    interval: str | None = None
    symbols: list[str] | None = None


class RunRequest(BaseModel):
    symbol: str
    candles: list[CandleRequest]
    params: dict[str, Any] = Field(default_factory=dict)


def _parse_datetime(value: str | None) -> datetime:
    if not value:
        return utc_now()
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="invalid datetime") from exc


def _candle(request: CandleRequest) -> Candle:
    return Candle(
        symbol=request.symbol,
        interval=request.interval,
        open_time=_parse_datetime(request.open_time),
        open=request.open,
        high=request.high,
        low=request.low,
        close=request.close,
        volume=request.volume,
        closed=request.closed,
    )


def _guard(engine: StrategyEngine, name: str):
    try:
        return engine.describe(name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"strategy not created: {name}") from exc


def create_router(engine: StrategyEngine) -> APIRouter:
    router = APIRouter()

    @router.get("/strategies")
    def list_strategies() -> dict[str, Any]:
        return {"available": engine.available_strategies(), "instances": engine.list_configs()}

    @router.get("/strategies/health")
    def health() -> dict[str, Any]:
        return engine.health()

    @router.get("/strategies/events")
    def events(limit: int = 50) -> list[dict[str, Any]]:
        return engine.events(limit)

    @router.post("/strategies", status_code=201)
    def create_strategy(request: CreateRequest) -> dict[str, Any]:
        try:
            engine.create(
                request.name,
                StrategyConfig(
                    name=request.name,
                    enabled=request.enabled,
                    params=request.params,
                    interval=request.interval,
                    symbols=request.symbols,
                ),
            )
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return engine.describe(request.name)

    @router.get("/strategies/{name}")
    def describe_strategy(name: str) -> dict[str, Any]:
        return _guard(engine, name)

    @router.put("/strategies/{name}/config")
    def update_config(name: str, request: ConfigRequest) -> dict[str, Any]:
        _guard(engine, name)
        if request.enabled is not None:
            engine.enable(name, request.enabled)
        if request.params is not None:
            engine.update_params(name, request.params)
        return engine.get_config(name)

    @router.post("/strategies/{name}/start")
    def start_strategy(name: str) -> dict[str, Any]:
        _guard(engine, name)
        engine.start(name)
        return engine.describe(name)

    @router.post("/strategies/{name}/stop")
    def stop_strategy(name: str) -> dict[str, Any]:
        _guard(engine, name)
        engine.stop(name)
        return engine.describe(name)

    @router.post("/strategies/{name}/run")
    def run_strategy(name: str, request: RunRequest) -> dict[str, Any]:
        _guard(engine, name)
        candles = [_candle(item) for item in request.candles]
        signal = engine.run(
            name,
            StrategyInput(symbol=request.symbol, candles=candles, params=request.params),
        )
        return {"signal": signal.to_dict() if signal else None}

    return router
