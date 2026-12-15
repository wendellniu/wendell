"""FastAPI router for running and querying backtests.

The engine is framework-agnostic; this module only adapts it to HTTP so the
dashboard can consume results directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.backtest.engine import BacktestEngine
from app.backtest.models import BacktestConfig, FillMode
from app.backtest.sweep import compare, run_sweep
from app.domain.models import Candle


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


class RunRequest(BaseModel):
    strategy_name: str
    symbol: str
    interval: str = "1m"
    candles: list[CandleRequest] = Field(default_factory=list)
    initial_capital: float = 10_000.0
    fee_bps: float = 10.0
    slippage_bps: float = 5.0
    fill_mode: FillMode = "market"
    limit_offset_bps: float = 5.0
    warmup_bars: int = 0
    max_weight: float = 1.0
    allow_short: bool = True
    strategy_params: dict[str, Any] = Field(default_factory=dict)
    seed: int = 42


class SweepRequest(RunRequest):
    param_grid: dict[str, list[Any]] = Field(default_factory=dict)
    rank_by: str = "sharpe_ratio"


class CompareRequest(BaseModel):
    run_ids: list[str] = Field(default_factory=list)


def _parse_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="invalid open_time") from exc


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


def _config(request: RunRequest) -> BacktestConfig:
    return BacktestConfig(
        strategy_name=request.strategy_name,
        symbol=request.symbol,
        interval=request.interval,
        initial_capital=request.initial_capital,
        fee_bps=request.fee_bps,
        slippage_bps=request.slippage_bps,
        fill_mode=request.fill_mode,
        limit_offset_bps=request.limit_offset_bps,
        warmup_bars=request.warmup_bars,
        max_weight=request.max_weight,
        allow_short=request.allow_short,
        strategy_params=dict(request.strategy_params),
        seed=request.seed,
    )


def create_router(engine: BacktestEngine) -> APIRouter:
    router = APIRouter()

    @router.get("/backtests/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "runs_stored": len(engine.store.list())}

    @router.post("/backtests/run")
    def run(request: RunRequest) -> dict[str, Any]:
        try:
            result = engine.run(_config(request), [_candle(item) for item in request.candles])
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return result.to_dict()

    @router.post("/backtests/sweep")
    def sweep(request: SweepRequest) -> dict[str, Any]:
        try:
            results = run_sweep(
                engine,
                _config(request),
                [_candle(item) for item in request.candles],
                request.param_grid,
                request.rank_by,
            )
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "results": [result.to_dict() for result in results],
            "comparison": compare(results),
        }

    @router.post("/backtests/compare")
    def compare_runs(request: CompareRequest) -> dict[str, Any]:
        return engine.store.compare(request.run_ids)

    @router.get("/backtests")
    def list_runs(limit: int = 50) -> list[dict[str, Any]]:
        results = engine.store.list()
        return [result.to_dict() for result in results[-max(limit, 0):]]

    @router.get("/backtests/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        result = engine.store.get(run_id)
        if result is None:
            raise HTTPException(status_code=404, detail=f"backtest not found: {run_id}")
        return result.to_dict()

    return router
