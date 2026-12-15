"""Market data HTTP endpoints.

The module runs with the mock adapter and in-memory stores by default, so the
whole pull→write→query flow is exercisable without exchange credentials,
PostgreSQL or Redis.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Request

from app.config import Settings
from app.market.cache import (
    candle_to_dict,
    orderbook_to_dict,
    ticker_to_dict,
    trade_to_dict,
)
from app.market.errors import MarketError
from app.market.service import MarketDataService

router = APIRouter(prefix="/api/v1/market", tags=["market"])


def _service(request: Request) -> MarketDataService:
    service = getattr(request.app.state, "market", None)
    if service is None:
        raise HTTPException(status_code=503, detail="market service not ready")
    return service


async def _guard(coro):  # pragma: no cover - thin error translation helper
    try:
        return await coro
    except MarketError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/adapters")
async def list_adapters() -> dict:
    return {"default": Settings().adapter, "available": ["mock", "binance", "okx"]}


@router.get("/candles")
async def get_candles(
    request: Request,
    symbol: str = Query(default_factory=lambda: Settings().symbol),
    interval: str = Query(default_factory=lambda: Settings().interval),
    limit: int = Query(default_factory=lambda: Settings().limit, ge=1, le=1000),
    persist: bool = True,
) -> dict:
    candles = await _guard(
        _service(request).fetch_and_store_candles(symbol, interval, limit, persist=persist)
    )
    return {"symbol": symbol, "interval": interval, "count": len(candles),
            "candles": [candle_to_dict(c) for c in candles]}


@router.get("/candles/stored")
async def get_stored_candles(
    request: Request,
    symbol: str = Query(default_factory=lambda: Settings().symbol),
    interval: str = Query(default_factory=lambda: Settings().interval),
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(500, ge=1, le=5000),
) -> dict:
    candles = await _service(request).get_candles(symbol, interval, start, end, limit)
    return {"symbol": symbol, "interval": interval, "count": len(candles),
            "candles": [candle_to_dict(c) for c in candles]}


@router.get("/ticker")
async def get_ticker(
    request: Request,
    symbol: str = Query(default_factory=lambda: Settings().symbol),
) -> dict:
    ticker = await _guard(_service(request).refresh_ticker(symbol))
    return ticker_to_dict(ticker)


@router.get("/orderbook")
async def get_orderbook(
    request: Request,
    symbol: str = Query(default_factory=lambda: Settings().symbol),
    depth: int = Query(20, ge=1, le=400),
) -> dict:
    book = await _guard(_service(request).refresh_order_book(symbol, depth))
    return orderbook_to_dict(book)


@router.get("/trades")
async def get_trades(
    request: Request,
    symbol: str = Query(default_factory=lambda: Settings().symbol),
    limit: int = Query(100, ge=1, le=500),
) -> dict:
    trades = await _guard(_service(request).refresh_trades(symbol, limit))
    return {"symbol": symbol, "count": len(trades),
            "trades": [trade_to_dict(t) for t in trades]}


@router.get("/snapshot")
async def get_snapshot(
    request: Request,
    symbol: str = Query(default_factory=lambda: Settings().symbol),
    kind: str = "ticker",
) -> dict:
    snapshot = await _service(request).get_snapshot(symbol, kind)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="snapshot not found")
    return {"symbol": symbol, "kind": kind, "data": snapshot}
