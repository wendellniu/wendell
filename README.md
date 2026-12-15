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

The dark trading-terminal frontend lives in `dashboard/` and combines live terminal and monitoring views. Start the backend first, then run:

```bash
cd dashboard
npm ci
npm run dev
```

Open the printed Vite URL. The dashboard defaults to the same-origin path `/api/v1`, and Vite proxies it (plus `/health`) to `http://127.0.0.1:8000`. Set `VITE_BACKEND_ORIGIN` before starting Vite to point the dev proxy at another backend origin.

The API Base URL can also be changed in the header and is persisted in `localStorage`. Press **连接** to save it, then **刷新** to reload health, candles, orders, strategy, signal, and risk data.

During development, browser requests use the Vite proxy, so cross-origin CORS errors are avoided for local integration. For a separately deployed frontend, the backend must still expose CORS middleware for that origin.

For the Multica local integration environment, start the dashboard with `VITE_BACKEND_ORIGIN=http://localhost:41000`.

生产构建检查：

```bash
npm run build
```

### 安全说明

界面只展示余额、盈亏、仓位与风控等聚合信息，不展示私钥、API secret 或完整账户凭证。策略启停与风控紧急关闭均为高风险操作，必须在二次确认弹窗中明确点击后才会执行。

> CORS：若前端与后端不同源，生产环境需配置 FastAPI CORS 中间件；本地开发使用 Vite 代理可规避。

部署、备份、监控、回滚与密钥轮换流程见 `docs/deployment.md`。

## Market data

- `GET /api/v1/market/candles?symbol=BTCUSDT&interval=1m&limit=500` fetches Binance spot candles through the adapter.
- `GET /api/v1/orders/binance` returns the current Binance order list consumed by the terminal.
- The terminal uses `limit=180`, renders candlesticks and volume with `lightweight-charts`, and supports period switching, crosshair, zoom, and fit-to-content.
- Add `persist=true` to upsert the returned candles into PostgreSQL.
- `GET /api/v1/market/candles/stored?symbol=BTCUSDT&interval=1m` queries persisted candles (shared by strategy and backtest).
- `GET /api/v1/market/ticker`, `/orderbook`, `/trades` refresh and cache real-time snapshots; `GET /api/v1/market/snapshot?kind=ticker` reads the latest snapshot.
- `GET /api/v1/market/adapters` lists available adapters.
- Interval values follow Binance formats such as `1m`, `1h`, and `1d`.

By default `MARKET_ADAPTER=mock` produces deterministic synthetic data and both stores are in-memory, so the full pull → write → query flow runs with **no exchange credentials, PostgreSQL or Redis**. Set `MARKET_ADAPTER=binance` / `okx` and `DATABASE_URL` / `REDIS_URL` to use live exchange adapters and persistent storage. All exchange interaction is confined to `app/market/adapter.py`; rate limiting, retries, WS reconnection and error translation are built in. Run the test suite with `uv run pytest`.

## Order execution

The execution module in `app/trading/` keeps business code isolated from exchange SDKs:

- `OrderRequest`, `Order`, `Fill`, and `OrderEvent` define the normalized order lifecycle.
- `BinanceOrderAdapter` and `OkxOrderAdapter` use an injected signed HTTP client; credentials are supplied only by the caller or environment/secrets.
- `MockOrderAdapter` provides deterministic paper/test paths without network access.
- `OrderExecutionService` validates requests, derives deterministic client order IDs, suppresses duplicate idempotency keys, retries transient submissions, records fills and cancellations, reconciles active orders, and appends an ordered audit log.
- Add an async listener with `service.subscribe(async_listener)` to feed strategy engines or dashboard event consumers.

Run execution tests with `uv run pytest tests/test_order_execution.py`.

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

## Backtest system

The backtester lives in `app/backtest/` and drives strategies through the same
`StrategyEngine.run` call live trading uses, so a strategy is never written in
two variants. Signals from a completed bar are filled at the **next bar's open**,
so results contain no look-ahead bias.

```text
app/backtest/
  models.py     # BacktestConfig / BacktestResult / metrics / trade records
  fees.py       # deterministic flat-bps fee and fixed-bps slippage models
  matching.py   # market + limit fill simulation, simulated position/ledger
  metrics.py    # return, max drawdown, Sharpe/Sortino, win rate, profit factor
  engine.py     # the backtest driver (strategy -> fills -> equity curve)
  store.py      # result persistence + side-by-side comparison
  sweep.py      # parameter grid search and ranking
  api.py        # FastAPI router for running/querying backtests
```

### Python usage

```python
from app.backtest import BacktestEngine, BacktestConfig
from app.domain.models import Candle  # your historical OHLCV series

engine = BacktestEngine()
result = engine.run(
    BacktestConfig(strategy_name="trend_following", symbol="BTCUSDT",
                   initial_capital=10_000, fee_bps=10, slippage_bps=5),
    candles,
)
print(result.metrics.total_return, result.metrics.max_drawdown, result.metrics.sharpe_ratio)
```

A run is fully reproducible: the `run_id` is a hash of the config and candles,
and the same inputs always produce byte-identical metrics, trades and equity
curve (wall-clock time is never part of the result). Results are saved through
the store; the default `JsonFileBacktestStore` appends to the path named by
`BACKTEST_RESULTS_PATH` (default `.data/backtest_results.jsonl`), so they
survive a restart. Use `InMemoryBacktestStore()` when a process-local store is
preferable.

### Parameter sweep and comparison

```python
from app.backtest.sweep import run_sweep, compare
results = run_sweep(
    engine, BacktestConfig("trend_following", "BTCUSDT"), candles,
    param_grid={"fast_period": [5, 9], "slow_period": [20, 21]},
    rank_by="sharpe_ratio",   # max_drawdown ranks lowest-is-best
)
print(compare(results)["best_by_metric"])
```

### HTTP API

Mounted at `/api/v1` by `app/main.py` (POST bodies carry the candle series):

- `POST /backtests/run` — run one backtest, return metrics, trades and equity curve.
- `POST /backtests/sweep` — run a parameter grid and return ranked results + comparison.
- `POST /backtests/compare` — compare stored runs by `run_ids`.
- `GET /backtests` — list stored runs.
- `GET /backtests/{run_id}` — fetch one stored result.
- `GET /backtests/health` — module health check.

`GET /health` reports overall service status. Results include a numeric equity
curve and metrics that the dashboard can render directly.

```bash
uv run pytest            # 46 tests: strategy engine + backtest module
uv run uvicorn app.main:app --reload
```

> Note: strategy output is a *suggestion*. Any live order path must still pass
> the risk module (EURO-8) before execution; the backtester never touches live
> orders.
