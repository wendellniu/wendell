import type {
  Candle,
  Health,
  OrderState,
  PaperAccountSummary,
  PaperPosition,
  PaperRiskEvent,
  RiskEvent,
  Signal,
  StrategyState,
} from "./api";
import type { EquityPoint } from "./monitorApi";

/**
 * 稳定的内置模拟数据源。
 *
 * 所有随机值由固定种子生成，因此每次加载得到相同结果，便于演示、截图与回归。
 * 仅用于前端展示，不包含任何真实账户、密钥或凭证信息。
 */
function seededRandom(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state * 1664525 + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

function isoMinutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60_000).toISOString();
}

export function mockHealth(): Health {
  return { status: "ok", environment: "paper (模拟数据)" };
}

export function mockCandles(symbol: string, interval: string, limit = 120): Candle[] {
  const rand = seededRandom(20261215);
  const base: Record<string, number> = {
    BTCUSDT: 67200,
    ETHUSDT: 3520,
    SOLUSDT: 178,
    BNBUSDT: 612,
    XRPUSDT: 0.62,
    DOGEUSDT: 0.16,
  };
  let price = base[symbol] ?? 100;
  const stepMs = interval.endsWith("h")
    ? 3_600_000
    : interval.endsWith("d")
      ? 86_400_000
      : 60_000;
  const now = Math.floor(Date.now() / stepMs) * stepMs;
  return Array.from({ length: limit }, (_, index) => {
    const drift = (rand() - 0.48) * price * 0.006;
    const open = price;
    const close = Math.max(0.0001, open + drift);
    const high = Math.max(open, close) * (1 + rand() * 0.003);
    const low = Math.min(open, close) * (1 - rand() * 0.003);
    const volume = 20 + rand() * 180;
    price = close;
    return {
      exchange: "binance",
      symbol,
      open_time: new Date(now - (limit - index) * stepMs).toISOString(),
      open: open.toFixed(4),
      high: high.toFixed(4),
      low: low.toFixed(4),
      close: close.toFixed(4),
      volume: volume.toFixed(2),
      closed: true,
    };
  });
}

export const MOCK_STRATEGIES: StrategyState[] = [
  {
    id: "strat-trend-btc",
    name: "双均线趋势跟踪",
    status: "running",
    symbol: "BTCUSDT",
    parameters: { fast: 10, slow: 30, interval: "1m" },
  },
  {
    id: "strat-mean-eth",
    name: "均值回归",
    status: "running",
    symbol: "ETHUSDT",
    parameters: { window: 20, zscore: 2, interval: "5m" },
  },
  {
    id: "strat-momentum-sol",
    name: "动量突破",
    status: "stopped",
    symbol: "SOLUSDT",
    parameters: { lookback: 15, threshold: 0.02 },
  },
];

export function mockStrategies(): StrategyState[] {
  return MOCK_STRATEGIES.map((item) => ({ ...item, parameters: { ...item.parameters } }));
}

export const MOCK_SIGNALS: Signal[] = [
  { strategy_id: "strat-trend-btc", symbol: "BTCUSDT", side: "long", action: "buy", created_at: isoMinutesAgo(2), reason: "快线上穿慢线，趋势转强" },
  { strategy_id: "strat-mean-eth", symbol: "ETHUSDT", side: "short", action: "sell", created_at: isoMinutesAgo(6), reason: "价格偏离均值 2.3 个标准差" },
  { strategy_id: "strat-trend-btc", symbol: "BTCUSDT", side: "long", action: "hold", created_at: isoMinutesAgo(11), reason: "趋势延续，持仓观望" },
  { strategy_id: "strat-momentum-sol", symbol: "SOLUSDT", side: "long", action: "buy", created_at: isoMinutesAgo(19), reason: "突破近 15 根 K 线高点" },
];

export function mockSignals(): Signal[] {
  return MOCK_SIGNALS.map((item) => ({ ...item }));
}

export const MOCK_RISK_EVENTS: RiskEvent[] = [
  { id: "re-1", level: "warning", rule: "MAX_POSITION", message: "SOLUSDT 仓位接近单标的上限", created_at: isoMinutesAgo(4) },
  { id: "re-2", level: "info", rule: "DAILY_LOSS", message: "当日回撤 1.2%，低于阈值", created_at: isoMinutesAgo(15) },
  { id: "re-3", level: "critical", rule: "MAX_DRAWDOWN", message: "组合回撤触发预警线", created_at: isoMinutesAgo(33) },
];

export function mockRiskEvents(): RiskEvent[] {
  return MOCK_RISK_EVENTS.map((item) => ({ ...item }));
}

export const MOCK_ORDERS: OrderState[] = [
  { order_id: "ORD-20261215-0081", client_order_id: "c-81", status: "filled", filled_quantity: "0.0020", average_fill_price: "67182.40", reason: null },
  { order_id: "ORD-20261215-0080", client_order_id: "c-80", status: "partially_filled", filled_quantity: "0.0012", average_fill_price: "67140.00", reason: "深度不足" },
  { order_id: "ORD-20261215-0079", client_order_id: "c-79", status: "rejected", filled_quantity: "0", average_fill_price: null, reason: "超过单笔名义金额上限" },
  { order_id: "ORD-20261215-0078", client_order_id: "c-78", status: "canceled", filled_quantity: "0", average_fill_price: null, reason: "用户撤单" },
];

export function mockOrders(): OrderState[] {
  return MOCK_ORDERS.map((item) => ({ ...item }));
}

export const MOCK_ACCOUNT: PaperAccountSummary = {
  balance: "10482.65",
  used_margin: "96.40",
  unrealized_pnl: "+182.65",
  realized_pnl: "+300.00",
  total_return_rate: "0.0483",
  open_positions: 2,
  initial_balance: "10000.00",
};

export function mockAccount(): PaperAccountSummary {
  return { ...MOCK_ACCOUNT };
}

export const MOCK_POSITIONS: PaperPosition[] = [
  {
    position_id: "POS-0001",
    symbol: "BTCUSDT",
    side: "long",
    entry_price: "66980.00",
    quantity: "0.0010",
    notional: "66.98",
    leverage: "1",
    margin_used: "66.98",
    opened_at: isoMinutesAgo(42),
    status: "open",
    realized_pnl: "0",
    fees_paid: "0.03",
    slippage_cost: "0.01",
    last_price: "67182.40",
  },
  {
    position_id: "POS-0002",
    symbol: "ETHUSDT",
    side: "short",
    entry_price: "3540.00",
    quantity: "0.0250",
    notional: "88.50",
    leverage: "1",
    margin_used: "88.50",
    opened_at: isoMinutesAgo(18),
    status: "open",
    realized_pnl: "0",
    fees_paid: "0.04",
    slippage_cost: "0.01",
    last_price: "3512.80",
  },
  {
    position_id: "POS-0000",
    symbol: "SOLUSDT",
    side: "long",
    entry_price: "174.00",
    quantity: "0.2000",
    notional: "34.80",
    leverage: "1",
    margin_used: "34.80",
    opened_at: isoMinutesAgo(120),
    status: "closed",
    realized_pnl: "+12.40",
    fees_paid: "0.02",
    slippage_cost: "0.01",
    last_price: "178.00",
  },
];

export function mockPositions(): PaperPosition[] {
  return MOCK_POSITIONS.map((item) => ({ ...item }));
}

export const MOCK_PAPER_RISKS: PaperRiskEvent[] = [
  { request_id: "req-1", action: "open_long", symbol: "BTCUSDT", accepted: true, reason: null, latency_ms: 12.4, created_at: isoMinutesAgo(2) },
  { request_id: "req-2", action: "open_short", symbol: "ETHUSDT", accepted: true, reason: null, latency_ms: 9.8, created_at: isoMinutesAgo(6) },
  { request_id: "req-3", action: "open_long", symbol: "DOGEUSDT", accepted: false, reason: "超过最大同时持仓数 2", latency_ms: 7.1, created_at: isoMinutesAgo(9) },
  { request_id: "req-4", action: "open_long", symbol: "SOLUSDT", accepted: false, reason: "单笔名义金额超过 50 USD", latency_ms: 6.5, created_at: isoMinutesAgo(14) },
];

export function mockPaperRisks(): PaperRiskEvent[] {
  return MOCK_PAPER_RISKS.map((item) => ({ ...item }));
}

/** 生成账户权益 / 盈亏曲线：固定种子，约 2 小时、每分钟一个点。 */
export function mockEquityHistory(count = 90): EquityPoint[] {
  const rand = seededRandom(881122);
  const points: EquityPoint[] = [];
  let realized = 0;
  let unrealized = 0;
  for (let index = 0; index < count; index += 1) {
    realized += Math.max(0, (rand() - 0.35) * 9);
    unrealized = (rand() - 0.45) * 160;
    const equity = 10000 + realized + unrealized;
    points.push({
      time: isoMinutesAgo((count - index) * 1),
      equity: Number(equity.toFixed(2)),
      realized: Number(realized.toFixed(2)),
      unrealized: Number(unrealized.toFixed(2)),
    });
  }
  return points;
}
