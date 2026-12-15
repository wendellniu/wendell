from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import asdict, is_dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.api.market import router as market_router
from app.backtest.api import create_router as backtest_router
from app.backtest.engine import BacktestEngine
from app.backtest.store import JsonFileBacktestStore
from app.domain.models import Candle, DerivativesSnapshot, NewsItem, utc_now
from app.logging_setup import configure_logging
from app.market.service import MarketDataService
from app.strategy.api import create_router as strategy_router
from app.strategy.engine import StrategyEngine
from app.trading.engine import PaperTradingEngine, RiskRejectedError
from app.config import get_settings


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
engine = PaperTradingEngine()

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


class CandleRequest(BaseModel):
    symbol: str = "BTCUSDT"
    interval: str = "1m"
    open_time: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    closed: bool = True


class DerivativesRequest(BaseModel):
    funding_rate: Decimal = Decimal("0")
    open_interest: Decimal = Decimal("0")
    long_short_ratio: Decimal = Decimal("1")
    basis: Decimal = Decimal("0")
    observed_at: str | None = None


class NewsRequest(BaseModel):
    title: str
    published_at: str | None = None
    source: str = "manual"
    is_announcement: bool = False


class AutoEvaluateRequest(BaseModel):
    symbol: str
    candles_by_interval: dict[str, list[CandleRequest]]
    derivatives: DerivativesRequest | None = None
    news: list[NewsRequest] = Field(default_factory=list)


class AutoOpenRequest(BaseModel):
    symbol: str
    side: Literal["long", "short"]
    notional: Decimal | None = None
    leverage: Decimal = Decimal("1")
    exchange_rtt_ms: float | None = None
    candles: list[CandleRequest]
    candles_by_interval: dict[str, list[CandleRequest]] = Field(default_factory=dict)
    derivatives: DerivativesRequest | None = None
    news: list[NewsRequest] = Field(default_factory=list)


class CloseRequest(BaseModel):
    fraction: Decimal = Decimal("1")
    reason: str = "manual"
    exchange_rtt_ms: float | None = None
    candles: list[CandleRequest]


class KillSwitchRequest(BaseModel):
    enabled: bool


class RiskRuleUpdateRequest(BaseModel):
    max_open_positions: int | None = None
    max_notional: Decimal | None = None
    max_total_exposure: Decimal | None = None
    max_position_concentration: Decimal | None = None
    max_drawdown: Decimal | None = None
    stop_loss: Decimal | None = None
    profit_target: Decimal | None = None
    min_confidence: float | None = None
    max_leverage: Decimal | None = None
    market_data_max_age_seconds: int | None = None
    blacklisted_symbols: list[str] | None = None
    kill_switch: bool | None = None


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "modules": ["market", "strategy", "backtest", "paper_trading"],
        "runs_stored": len(backtest_engine.store.list()),
    }


def _parse_datetime(value: str | None) -> datetime:
    if not value:
        return utc_now()
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError) as error:
        raise HTTPException(status_code=422, detail="invalid datetime") from error


def _candle(request: CandleRequest, symbol: str) -> Candle:
    return Candle(
        symbol=symbol,
        interval=request.interval,
        open_time=_parse_datetime(request.open_time),
        open=request.open,
        high=request.high,
        low=request.low,
        close=request.close,
        volume=request.volume,
        closed=request.closed,
    )


def _derivatives(request: DerivativesRequest | None, symbol: str) -> DerivativesSnapshot | None:
    if request is None:
        return None
    return DerivativesSnapshot(
        symbol=symbol,
        funding_rate=request.funding_rate,
        open_interest=request.open_interest,
        long_short_ratio=request.long_short_ratio,
        basis=request.basis,
        observed_at=_parse_datetime(request.observed_at),
    )


def _news(requests: list[NewsRequest]) -> list[NewsItem]:
    return [
        NewsItem(
            title=item.title,
            published_at=_parse_datetime(item.published_at),
            source=item.source,
            is_announcement=item.is_announcement,
        )
        for item in requests
    ]


def _normalize_candles(items: list[CandleRequest], symbol: str) -> list[Candle]:
    return [_candle(item, symbol) for item in items]


def _json_ready(value):
    if is_dataclass(value):
        return {key: _json_ready(item) for key, item in asdict(value).items()}
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (set, frozenset)):
        return [_json_ready(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_ready(item) for item in value]
    return value


@app.post("/api/v1/auto/evaluate")
def evaluate_signal(request: AutoEvaluateRequest) -> dict:
    candles = {interval: _normalize_candles(items, request.symbol) for interval, items in request.candles_by_interval.items()}
    signal = engine.evaluate(request.symbol, candles, _derivatives(request.derivatives, request.symbol), _news(request.news))
    return _json_ready({
        "direction": signal.direction,
        "score": signal.score,
        "confidence": signal.confidence,
        "recommended_amount": signal.recommended_amount,
        "reasons": signal.reasons,
        "factors": [asdict(factor) for factor in signal.factors],
        "decision_latency_ms": signal.decision_latency_ms,
    })


@app.post("/api/v1/auto/orders")
def open_auto_position(request: AutoOpenRequest) -> dict:
    candles_by_interval = dict(request.candles_by_interval)
    candles_by_interval.setdefault("1m", request.candles)
    normalized = {interval: _normalize_candles(items, request.symbol) for interval, items in candles_by_interval.items()}
    signal = engine.evaluate(request.symbol, normalized, _derivatives(request.derivatives, request.symbol), _news(request.news))
    try:
        position = engine.open_position(
            request.symbol,
            request.side,
            signal,
            normalized.get("1m", []),
            request.notional,
            request.leverage,
            request.exchange_rtt_ms,
        )
    except RiskRejectedError as error:
        raise HTTPException(
            status_code=422,
            detail=_json_ready({"reason": error.reason, "risk_event": error.event}),
        ) from error
    return {
        "signal": {
            "direction": signal.direction,
            "confidence": signal.confidence,
            "recommended_amount": signal.recommended_amount,
            "reasons": signal.reasons,
        },
        "position": _json_ready(position),
    }


@app.post("/api/v1/auto/positions/{position_id}/close")
def close_auto_position(position_id: str, request: CloseRequest) -> dict:
    candles = [_candle(item, item.symbol) for item in request.candles]
    try:
        trade = engine.close_position(position_id, candles, request.fraction, reason=request.reason, exchange_rtt_ms=request.exchange_rtt_ms)
    except RiskRejectedError as error:
        raise HTTPException(
            status_code=422,
            detail={"reason": error.reason, "risk_event": error.event.__dict__},
        ) from error
    return _json_ready(trade)


@app.get("/api/v1/auto/positions")
def list_positions() -> list[dict]:
    return [_json_ready(item) for item in engine.positions.values()]


@app.get("/api/v1/auto/decisions")
def list_decisions() -> list[dict]:
    return [_json_ready(item) for item in engine.decisions]


@app.get("/api/v1/auto/trades")
def list_trades() -> list[dict]:
    return [_json_ready(item) for item in engine.trades]


@app.get("/api/v1/account/summary")
def account_summary(symbol: str | None = None, price: Decimal | None = None) -> dict:
    price_by_symbol = {symbol: price} if symbol and price is not None else None
    return _json_ready(engine.account_summary(price_by_symbol))


@app.get("/api/v1/risk/events")
def risk_events() -> list[dict]:
    return [_json_ready(item) for item in engine.risk_events]


@app.get("/api/v1/risk/config")
def risk_config() -> dict:
    return _json_ready(engine.risk_config)


@app.get("/api/v1/risk/config/history")
def risk_config_history() -> list[dict]:
    return [_json_ready(item) for item in engine.risk_config_events]


@app.post("/api/v1/risk/config")
def update_risk_config(request: RiskRuleUpdateRequest) -> dict:
    changes = request.model_dump(exclude_unset=True)
    try:
        config = engine.update_risk_rules("api", **changes)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return _json_ready(config)


@app.get("/api/v1/risk/status")
def risk_status(symbol: str | None = None, price: Decimal | None = None) -> dict:
    price_by_symbol = {symbol: price} if symbol and price is not None else None
    return _json_ready(engine.risk_status(price_by_symbol))


@app.get("/api/v1/metrics/latency")
def latency_metrics() -> dict:
    return engine.performance_stats()


@app.post("/api/v1/risk/kill-switch")
def set_kill_switch(request: KillSwitchRequest) -> dict:
    engine.kill_switch = request.enabled
    return {"kill_switch": request.enabled}
