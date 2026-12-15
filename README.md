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

- `GET /api/v1/market/candles?symbol=BTCUSDT&interval=1m&limit=500` fetches Binance spot candles through the adapter.
- `GET /api/v1/orders/binance` returns the current Binance order list consumed by the terminal.
- The terminal uses `limit=180`, renders candlesticks and volume with `lightweight-charts`, and supports period switching, crosshair, zoom, and fit-to-content.
- Add `persist=true` to upsert the returned candles into PostgreSQL.
- `GET /api/v1/market/candles/stored?symbol=BTCUSDT&interval=1m` queries persisted candles.
- Interval values follow Binance formats such as `1m`, `1h`, and `1d`.

## Unified configuration

- `GET /api/v1/config` returns validated runtime configuration; `POST /api/v1/config` validates, persists, audits, and hot-reloads it.
- Non-secret values are written atomically to `RUNTIME_CONFIG_PATH` (default: `data/runtime-config.json`).
- Binance and LLM secrets are encrypted at rest with `CONFIG_MASTER_KEY_PATH`; API responses expose status and masks, never plaintext.
- The Dashboard settings control panel groups connection, market, auto-trading, risk, credential/model, and advanced settings.
- Safe defaults are Paper mode, Live disabled, auto-trading disabled, and Kill Switch off. Risk toggles require browser-side confirmation.
- Run backend and frontend checks with `uv run pytest -q` and `cd dashboard && npm run build && npm test -- --run`.

## Extension conventions

- Market data, strategy, execution, and risk integrations implement the abstract classes in `app/domain/interfaces.py`.
- Exchange adapters stay in adapter modules; domain code consumes only normalized models and interfaces.
- Services share PostgreSQL sessions through `DatabaseSessionManager` and Redis clients through `RedisManager`.
- New configuration values are added to `Settings` so they remain typed and documented through `.env.example`.
