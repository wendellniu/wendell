export type Health = { status: string; environment: string };

export type Candle = {
  exchange: string;
  symbol: string;
  open_time: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  closed: boolean;
};

export type OrderState = {
  order_id: string;
  client_order_id: string;
  status: string;
  filled_quantity: string;
  average_fill_price: string | null;
  reason: string | null;
};

export type OrderAction = "submit" | "cancel" | "query";

export type PaperFactor = {
  name: string;
  score: number;
  weight: number;
  reason: string;
};

export type PaperDecision = {
  symbol: string;
  direction: "long" | "short" | "hold";
  score: number;
  confidence: number;
  recommended_amount: string;
  reasons: string[];
  factors: PaperFactor[];
  decision_latency_ms: number;
};

export type PaperPosition = {
  position_id: string;
  symbol: string;
  side: "long" | "short";
  entry_price: string;
  quantity: string;
  notional: string;
  leverage: string;
  margin_used: string;
  status: "open" | "closed";
  realized_pnl: string;
  last_price: string;
};

export type PaperRiskEvent = {
  request_id: string;
  action: string;
  symbol: string;
  accepted: boolean;
  reason: string | null;
  latency_ms: number;
  created_at: string;
};

export type PaperAccountSummary = {
  balance: string;
  used_margin: string;
  unrealized_pnl: string;
  realized_pnl: string;
  total_return_rate: string;
  open_positions: number;
  initial_balance: string;
};

export type PaperLatencyStats = {
  decision_latency_avg_ms: number | null;
  decision_latency_p95_ms: number | null;
  risk_latency_avg_ms: number | null;
  exchange_rtt_avg_ms: number | null;
};

export type PaperSnapshot = {
  summary: PaperAccountSummary;
  positions: PaperPosition[];
  decisions: PaperDecision[];
  riskEvents: PaperRiskEvent[];
  latency: PaperLatencyStats;
};

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const message =
      typeof body?.detail === "string" ? body.detail : `HTTP ${response.status}`;
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as T;
}

export async function fetchHealth(baseUrl: string) {
  return requestJson<Health>(`${baseUrl}/health`);
}

export async function fetchCandles(
  baseUrl: string,
  symbol: string,
  interval: string,
) {
  return requestJson<Candle[]>(
    `${baseUrl}/api/v1/market/candles?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}&limit=50`,
  );
}

export async function submitOrder(baseUrl: string, body: Record<string, unknown>) {
  return requestJson<OrderState>(`${baseUrl}/api/v1/orders`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function cancelOrder(baseUrl: string, orderId: string) {
  return requestJson<OrderState>(
    `${baseUrl}/api/v1/orders/${encodeURIComponent(orderId)}/cancel`,
    { method: "POST" },
  );
}

export async function queryOrder(baseUrl: string, orderId: string) {
  return requestJson<OrderState>(
    `${baseUrl}/api/v1/orders/${encodeURIComponent(orderId)}`,
  );
}

export async function fetchPaperSnapshot(baseUrl: string): Promise<PaperSnapshot> {
  const [summary, positions, decisions, riskEvents, latency] = await Promise.all([
    requestJson<PaperAccountSummary>(`${baseUrl}/api/v1/account/summary`),
    requestJson<PaperPosition[]>(`${baseUrl}/api/v1/auto/positions`),
    requestJson<PaperDecision[]>(`${baseUrl}/api/v1/auto/decisions`),
    requestJson<PaperRiskEvent[]>(`${baseUrl}/api/v1/risk/events`),
    requestJson<PaperLatencyStats>(`${baseUrl}/api/v1/metrics/latency`),
  ]);
  return {
    summary,
    positions: positions.filter((position) => position.status === "open"),
    decisions,
    riskEvents,
    latency,
  };
}
