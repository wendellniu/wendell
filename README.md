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

## Paper contract trading

The built-in paper trading service is the only supported automatic trading mode. Run:

```bash
uv run uvicorn app.main:app --reload
```

Key endpoints:

- `POST /api/v1/auto/evaluate` — returns direction, score, confidence, reasons, factors, and recommended amount.
- `POST /api/v1/auto/orders` — opens a paper long/short after risk checks.
- `POST /api/v1/auto/positions/{position_id}/close` — supports partial and full closes.
- `GET /api/v1/account/summary` — balance, margin, unrealized/realized PnL, and cumulative return.
- `GET /api/v1/auto/positions`, `GET /api/v1/auto/decisions`, `GET /api/v1/auto/trades`
- `GET /api/v1/risk/events`, `GET /api/v1/metrics/latency`, `POST /api/v1/risk/kill-switch`

Hard limits:

- Paper-only automatic mode; live trading requires a separately reviewed execution adapter and dedicated credentials.
- Maximum order notional: `50 USD`, regardless of leverage.
- Maximum concurrent open positions: `2`.
- Opening is rejected for stale/missing candles, low confidence, blacklisted symbols, risk limits, or an enabled kill switch.
- Every open/close decision records risk and latency data. Exchange RTT can be supplied as `exchange_rtt_ms`.

## Extension conventions

- Market data, strategy, execution, and risk integrations implement the abstract classes in `app/domain/interfaces.py`.
- Exchange adapters stay in adapter modules; domain code consumes only normalized models and interfaces.
- Services share PostgreSQL sessions through `DatabaseSessionManager` and Redis clients through `RedisManager`.
- New configuration values are added to `Settings` so they remain typed and documented through `.env.example`.
