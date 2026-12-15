"""FastAPI application entry point."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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


app = FastAPI(title="Quant Platform Market Data", version="0.1.0", lifespan=lifespan)

_origins = os.getenv("CORS_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins] or ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "module": "market"}


app.include_router(market_router)
