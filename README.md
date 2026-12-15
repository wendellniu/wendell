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

## Dashboard terminal

The dark trading-terminal frontend lives in `dashboard/`. Start the backend first, then run:

```bash
cd dashboard
npm install
npm run dev
```

Open the printed Vite URL. The dashboard defaults to the same-origin path `/api/v1`, and Vite proxies it (plus `/health`) to `http://127.0.0.1:8000`. Set `VITE_BACKEND_ORIGIN` before starting Vite to point the dev proxy at another backend origin.

The API Base URL can also be changed in the header and is persisted in `localStorage`. Press **连接** to save it, then **刷新** to reload health, candles, orders, strategy, signal, and risk data.

During development, browser requests use the Vite proxy, so cross-origin CORS errors are avoided for local integration. For a separately deployed frontend, the backend must still expose CORS middleware for that origin.

For the Multica local integration environment, start the dashboard with `VITE_BACKEND_ORIGIN=http://localhost:41000`.

> CORS: when calling the dashboard from another origin, configure FastAPI CORS middleware before production integration.

Run the production build check:

```bash
npm run build
```

## Market data

- `GET /api/v1/market/candles?symbol=BTCUSDT&interval=1m&limit=500` fetches Binance Futures candles through the adapter.
- `GET /api/v1/orders/binance` returns the current Binance order list consumed by the terminal.
- The terminal uses `limit=180`, renders candlesticks and volume with `lightweight-charts`, and supports period switching, crosshair, zoom, and fit-to-content.
- Add `persist=true` to upsert the returned candles into PostgreSQL.
- `GET /api/v1/market/candles/stored?symbol=BTCUSDT&interval=1m` queries persisted candles.
- Interval values follow Binance formats such as `1m`, `1h`, and `1d`.

## Extension conventions

- Market data, strategy, execution, and risk integrations implement the abstract classes in `app/domain/interfaces.py`.
- Exchange adapters stay in adapter modules; domain code consumes only normalized models and interfaces.
- Services share PostgreSQL sessions through `DatabaseSessionManager` and Redis clients through `RedisManager`.
- New configuration values are added to `Settings` so they remain typed and documented through `.env.example`.

## Automated futures scan

The backend discovers every active USDT Futures contract from `/fapi/v1/exchangeInfo`; there is no symbol allowlist. The scanner filters by 24-hour quote volume, adds funding rate, 15-minute momentum, volatility, and trend context, then asks the configured LLM for one schema-validated decision.

- `GET /api/v1/futures/universe` — dynamic contract universe.
- `POST /api/v1/auto/scan` — run the prefilter and LLM decision pass.
- `GET /api/v1/auto/status` — scanner progress, candidate/decision counts, and safety state.
- `GET /api/v1/auto/execution-log` — Paper execution results.
- `GET /api/v1/auto/risk-audit` — accepted/rejected auto decisions.
- `GET /api/v1/auto/scan/last` — return the latest scan result.
- `GET /api/v1/auto/decisions` — decision and rejection journal.

The auto loop starts with the API process. It reloads `exchangeInfo`, filters by liquidity, enriches 5m/15m/1h momentum, trend, volatility, funding, open-interest, depth, and anomaly context, validates each LLM decision against a strict schema, then applies centralized risk controls before Paper execution.

## Risk controls

- `50 USD` maximum opening/partial-close notional.
- Maximum two automatic positions and `3x` automatic leverage.
- Configurable whitelist/blacklist and daily loss limit.
- Exchange rate limiting, retry backoff, market-data circuit breaker, and decision-risk audit.
- `KILL_SWITCH_ENABLED=true` blocks every automatic order.

Paper is the only automatic execution path. `LIVE_TRADING_ENABLED` and `LIVE_AUTO_TRADING_ENABLED` default to false; live submission remains separately guarded.

## Production

```bash
./scripts/start-production.sh
```

This starts Dashboard `5173`, API `41000`, and Paper API `41010`. Logs are written to `logs/` and process handles to `pids/`. Use `Ctrl+C` to stop the foreground launcher; use the included `Procfile` with a process manager for detached deployment. Keep `LIVE_*` flags off until credentials, Futures permission, and IP allowlist are independently verified.
