# Quant Platform Backend

This repository contains the Python backend skeleton for the cryptocurrency quantitative trading platform. The stack is FastAPI, SQLAlchemy Async, PostgreSQL, Redis, and Uvicorn.

## Project layout

```text
app/
  config.py         # Typed settings loaded from environment variables and .env
  logging_setup.py  # Uniform structured-style logging setup
  database.py       # Async SQLAlchemy session lifecycle
  redis_client.py   # Managed Redis client lifecycle
  main.py           # FastAPI application and /health entry point
  domain/models.py  # Core market, order, signal, and strategy models
  domain/interfaces.py # Module boundary contracts
  market/adapter.py  # Exchange abstraction and Binance spot adapter
  market/service.py  # Unified market data service boundary
  market/repository.py # Candle persistence contracts and SQLAlchemy repository
tests/              # Minimal smoke and contract tests
```

## Local setup

1. Copy `.env.example` to `.env` and adjust PostgreSQL and Redis credentials if needed.
2. Install and run:

```bash
uv sync --extra dev
uv run python -m app.market.init_db
uv run pytest
uv run uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/health` to verify the service, and `/docs` for the generated API schema.

## Dashboard prototype

The lightweight frontend lives in `dashboard/`. Start the backend first, then run:

```bash
cd dashboard
npm install
npm run dev
```

Open the printed Vite URL, enter the backend API Base URL (default: `http://127.0.0.1:8000`), and press **连接**. The value is persisted in `localStorage`.

> CORS: when calling the dashboard from another origin, configure FastAPI CORS middleware before production integration.

Run the production build check:

```bash
npm run build
```

## Market data

- `GET /api/v1/market/candles?symbol=BTCUSDT&interval=1m&limit=500` fetches Binance spot candles through the adapter.
- Add `persist=true` to upsert the returned candles into PostgreSQL.
- `GET /api/v1/market/candles/stored?symbol=BTCUSDT&interval=1m` queries persisted candles.
- Interval values follow Binance formats such as `1m`, `1h`, and `1d`.

## Extension conventions

- Market data, strategy, execution, and risk integrations implement the abstract classes in `app/domain/interfaces.py`.
- Exchange adapters stay in adapter modules; domain code consumes only normalized models and interfaces.
- Services share PostgreSQL sessions through `DatabaseSessionManager` and Redis clients through `RedisManager`.
- New configuration values are added to `Settings` so they remain typed and documented through `.env.example`.

## Strategy engine

A framework-agnostic, reusable engine lives in `app/strategy/`. Strategies emit one
standardized `Signal` (direction / strength / `PositionSuggestion` / reason) that is
shared by live trading and backtesting, so strategy code is never forked.

```text
app/strategy/
  types.py        # StrategyInput, Signal, PositionSuggestion, config, run events
  indicators.py   # pure SMA / EMA / rolling mean / std / z-score
  base.py         # Strategy ABC + @register_strategy catalogue
  strategies.py   # built-ins: trend_following, mean_reversion
  engine.py       # registry, lifecycle, params/enable management, audit events
  adapters.py     # BacktestStrategyAdapter (same run path as live)
  api.py          # optional FastAPI management router
```

Quick start (no infrastructure required):

```bash
python3 -m unittest discover -s tests -v          # or: uv run pytest
python3 -c "from app.strategy.engine import StrategyEngine; e = StrategyEngine(); print(e.health())"
```

Mount the HTTP management interface in FastAPI:

```python
from app.strategy.api import create_router, default_engine
app.include_router(create_router(default_engine), prefix="/api/v1")
```

Endpoints: `GET /strategies`, `POST /strategies`, `GET/PUT /strategies/{name}/config`,
`POST /strategies/{name}/start|stop|run`, `GET /strategies/events`, `GET /strategies/health`.

### Adding a strategy

Subclass `Strategy`, decorate with `@register_strategy`, implement `compute_signal`.
No engine code changes are required:

```python
from app.strategy.base import Strategy, register_strategy
from app.strategy.types import Signal, PositionSuggestion, StrategyInput

@register_strategy
class MyStrategy(Strategy):
    name = "my_strategy"

    def compute_signal(self, inp: StrategyInput) -> Signal:
        return Signal(
            symbol=inp.symbol, direction="hold", strength=0.0, reason="demo",
            suggestion=PositionSuggestion(side="flat", target_weight=0.0),
            strategy_name=self.name, strategy_version=self.version,
        )
```

Then `engine.create("my_strategy")`, `engine.start("my_strategy")`, and
`engine.run("my_strategy", StrategyInput(...))`.

### Backtest integration

`BacktestStrategyAdapter(engine, "trend_following").run(candles, "BTCUSDT")`
drives the strategy through the identical `engine.run` path and returns the
same standardized signals; the backtest module (EURO-11) consumes them directly.

> Note: signals are suggestions only. Every order path must still pass risk
> checks in the risk module (EURO-8) before execution.
