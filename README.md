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

## Dashboard（监控面板 / 交易终端）

前端位于 `dashboard/`，包含两个视图：

- **监控面板**（默认）：账户权益与盈亏曲线、KPI 概览（余额/保证金/未实现盈亏/已实现盈亏/收益率/开放仓位）、实时持仓、订单记录、自动决策、风控告警、交易信号与操作日志。提供策略启停与风控紧急关闭入口，所有关键操作均需二次确认。
- **交易终端**：专业 K 线、下单/撤单、Paper/实盘切换（实盘需显式开启）与策略状态展示。

### 本地运行

```bash
cd dashboard
npm ci
npm run dev
```

打开 Vite 输出的 URL。默认以**模拟数据**启动（`settings.mockMode = true`），无需任何后端即可查看完整监控面板；点击顶部「模拟数据 · 点击切真实」可切换到真实 API。API Base URL、交易对、刷新间隔等可在「设置」中修改并持久化到 `localStorage`。

生产构建检查：

```bash
npm run build
```

### 数据源与接口

Vite 开发代理在 `vite.config.ts` 中配置（`VITE_BACKEND_ORIGIN` / `VITE_PAPER_BACKEND_ORIGIN` 可覆盖）：

- 主后端 `/api/v1`：健康检查、K 线、策略、信号、风控事件、订单。
- Paper 后端 `/paper/api/v1`：账户汇总、持仓、自动决策与风控事件。
- 监控扩展接口：
  - `GET /account/equity-history` → `EquityPoint[]`（账户权益/盈亏曲线）
  - `POST /strategies/{id}/start`、`POST /strategies/{id}/stop` → `{ id, status }`
  - `POST /auto/emergency-close` → `{ closed, message }`

后端未实现某接口时（404）前端展示空状态而非报错；其他失败展示错误原因并写入操作日志。所有列表都实现了加载/空/错误状态。

### 安全说明

界面只展示余额、盈亏、仓位与风控等聚合信息，不展示私钥、API secret 或完整账户凭证。策略启停与风控紧急关闭均为高风险操作，必须在二次确认弹窗中明确点击后才会执行。

> CORS：若前端与后端不同源，生产环境需配置 FastAPI CORS 中间件；本地开发使用 Vite 代理可规避。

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
