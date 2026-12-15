"""FastAPI application entry point.

Routes from each module are mounted under ``/api/v1``; ``/health`` provides a
single liveness probe. A shared ``StrategyEngine`` instance is used by both the
strategy API and the backtest engine so live and historical runs register and
execute strategies through the exact same code path.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.backtest.api import create_router as backtest_router
from app.backtest.engine import BacktestEngine
from app.backtest.store import JsonFileBacktestStore
from app.strategy.api import create_router as strategy_router
from app.strategy.engine import StrategyEngine

app = FastAPI(title="Quant Platform Backend", version="0.1.0")

# The dashboard may be served from a different origin during local development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

strategy_engine = StrategyEngine()
backtest_engine = BacktestEngine(
    strategy_engine=strategy_engine,
    store=JsonFileBacktestStore(),
)

app.include_router(strategy_router(strategy_engine), prefix="/api/v1")
app.include_router(backtest_router(backtest_engine), prefix="/api/v1")


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "modules": ["strategy", "backtest"],
        "runs_stored": len(backtest_engine.store.list()),
    }
