"""FastAPI application entry point.

Routes from each module are mounted under ``/api/v1``; ``/health`` provides a
single liveness probe. A shared ``StrategyEngine`` instance is used by both the
strategy API and the backtest engine so live and historical runs register and
execute strategies through the exact same code path.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.backtest.api import create_router as backtest_router
from app.backtest.engine import BacktestEngine
from app.backtest.store import JsonFileBacktestStore
from app.strategy.api import create_router as strategy_router
from app.strategy.engine import StrategyEngine
from app.api.market import router as market_router
from app.config import get_settings
from app.logging_setup import configure_logging
from app.market.service import MarketDataService


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging(os.getenv("LOG_LEVEL", "INFO"))
    settings = get_settings()
    app.state.market = MarketDataService.build(settings)
    try:
        yield
    finally:
        await app.state.market.close()


app = FastAPI(title="Quant Platform Backend", version="0.1.0", lifespan=lifespan)

_origins = os.getenv("CORS_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins] or ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(market_router)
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
        "modules": ["market", "strategy", "backtest"],
        "runs_stored": len(backtest_engine.store.list()),
    }
