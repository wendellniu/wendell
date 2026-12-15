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
