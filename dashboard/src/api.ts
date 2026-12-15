export type Health = { status: string; environment: string };

export type Candle = {
  exchange: string;
  symbol: string;
  interval: string;
  open_time: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  quote_volume: string;
  trades: number;
  taker_buy_volume: string;
  taker_buy_quote_volume: string;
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

export type OrderFill = {
  id: string;
  order_id: string;
  exchange_trade_id: string | null;
  quantity: string;
  price: string;
  commission: string;
  commission_asset: string | null;
  executed_at: string;
};

export type OrderAction = "submit" | "cancel" | "query";

export type StrategyState = {
  id: string;
  name: string;
  status: string;
  symbol: string;
  parameters: Record<string, string | number | boolean>;
};

export type Signal = {
  strategy_id: string;
  symbol: string;
  side: string;
  action: string;
  created_at: string;
  reason: string;
};

export type RiskEvent = {
  id: string;
  level: string;
  rule: string;
  message: string;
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

export type LiveAccountSummary = {
  configured: boolean;
  reason?: string;
  wallet_balance: string;
  unrealized_pnl: string;
  margin_balance: string;
  available_balance: string;
  initial_margin: string;
  maintenance_margin: string;
  unrealized_return_rate: string;
};

export type PaperPosition = {
  position_id: string;
  symbol: string;
  side: string;
  entry_price: string;
  quantity: string;
  notional: string;
  leverage: string;
  margin_used: string;
  opened_at: string;
  status: string;
  realized_pnl: string;
  fees_paid: string;
  slippage_cost: string;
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

export type PaperOrderResponse = {
  signal: Record<string, unknown>;
  position: PaperPosition;
};

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

function healthPath(baseUrl: string) {
  return baseUrl.replace(/\/api\/v1\/?$/, "") || "";
}

async function requestJson<T>(
  url: string,
  init: RequestInit = {},
  retries = 0,
  timeoutMs = 8000,
): Promise<T> {
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    try {
      const response = await fetch(url, {
        ...init,
        signal: AbortSignal.timeout(timeoutMs),
      });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const message = typeof detail === "string"
      ? detail
      : typeof detail?.reason === "string"
        ? detail.reason
        : Array.isArray(detail) && detail[0]?.msg
          ? detail.map((item: { msg: string }) => item.msg).join("; ")
        : `HTTP ${response.status}`;
    throw new ApiError(message, response.status);
  }
      return (await response.json()) as T;
    } catch (error) {
      const retriable = retries > attempt && !(error instanceof ApiError);
      if (!retriable) {
        throw error instanceof ApiError
          ? error
          : new ApiError("后端连接失败，请确认服务已启动", 0);
      }
      await new Promise((resolve) => setTimeout(resolve, 250 * (attempt + 1)));
    }
  }
  throw new ApiError("后端连接失败，请确认服务已启动", 0);
}

export async function fetchHealth(baseUrl: string) {
  return requestJson<Health>(`${healthPath(baseUrl)}/health`, {}, 1);
}

export async function fetchCandles(
  baseUrl: string,
  symbol: string,
  interval: string,
  limit = 180,
) {
  return requestJson<Candle[]>(
    `${baseUrl}/market/candles?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}&limit=${limit}`,
    {},
    1,
    12000,
  );
}

export async function fetchStrategies(baseUrl: string) {
  return requestJson<StrategyState[]>(`${baseUrl}/strategies`, {}, 1);
}

export async function fetchSignals(baseUrl: string) {
  const strategies = await fetchStrategies(baseUrl);
  const responses = await Promise.all(strategies.map(async (strategy) => {
    try {
      return await requestJson<Signal[]>(
        `${baseUrl}/strategies/${strategy.id}/signals?limit=50`,
        {},
        1,
      );
    } catch (error) {
      const status = (error as { status?: number }).status;
      if (status === 404) return [];
      throw error;
    }
  }));
  return responses.flat();
}

export async function fetchRiskEvents(baseUrl: string) {
  try {
    return await requestJson<RiskEvent[]>(`${baseUrl}/risk/events`, {}, 1);
  } catch (error) {
    const status = (error as { status?: number }).status;
    if (status === 404) return [];
    throw error;
  }
}

export async function fetchPaperAccountSummary(baseUrl: string) {
  return requestJson<PaperAccountSummary>(`${baseUrl}/account/summary`, {}, 1);
}

export async function fetchLiveAccountSummary(baseUrl: string) {
  return requestJson<LiveAccountSummary>(`${healthPath(baseUrl)}/api/v1/live/account/summary`, {}, 0);
}

export async function fetchPaperPositions(baseUrl: string) {
  return requestJson<PaperPosition[]>(`${baseUrl}/auto/positions`, {}, 1);
}

export async function fetchPaperRiskEvents(baseUrl: string) {
  return requestJson<PaperRiskEvent[]>(`${baseUrl}/risk/events`, {}, 1);
}

export async function fetchOrders(baseUrl: string, exchange: string, symbol?: string) {
  const query = symbol ? `?symbol=${encodeURIComponent(symbol)}` : "";
  return requestJson<OrderState[]>(`${baseUrl}/orders/${encodeURIComponent(exchange)}${query}`, {}, 1);
}

export async function submitOrder(baseUrl: string, body: Record<string, unknown>) {
  return requestJson<OrderState>(`${baseUrl}/orders`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function submitPaperOrder(baseUrl: string, body: Record<string, unknown>) {
  return requestJson<PaperOrderResponse>(`${baseUrl}/auto/orders`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function cancelOrder(baseUrl: string, exchange: string, orderId: string) {
  return requestJson<OrderState>(
    `${baseUrl}/orders/${encodeURIComponent(exchange)}/${encodeURIComponent(orderId)}`,
    { method: "DELETE" },
  );
}

export async function queryOrder(baseUrl: string, exchange: string, orderId: string) {
  return requestJson<OrderState>(
    `${baseUrl}/orders/${encodeURIComponent(exchange)}/${encodeURIComponent(orderId)}`,
  );
}

export async function fetchOrderFills(baseUrl: string, exchange: string, orderId: string) {
  return requestJson<OrderFill[]>(
    `${baseUrl}/orders/${encodeURIComponent(exchange)}/${encodeURIComponent(orderId)}/fills`,
    {},
    1,
  );
}

export type CredentialStatus = {
  configured: boolean;
  persisted?: boolean;
  key_id: string | null;
  updated_at: string | null;
};

export type LLMProviderType = "openai" | "anthropic" | "azure_openai" | "openai_compatible";

export type LLMProviderTemplate = {
  id: LLMProviderType;
  label: string;
  default_model: string;
  default_api_base_url: string;
};

export const LOCAL_LLM_PROVIDERS: LLMProviderTemplate[] = [
  { id: "openai", label: "OpenAI", default_model: "gpt-4.1-mini", default_api_base_url: "https://api.openai.com/v1" },
  { id: "anthropic", label: "Anthropic", default_model: "claude-sonnet-4-5", default_api_base_url: "https://api.anthropic.com" },
  { id: "azure_openai", label: "Azure OpenAI", default_model: "gpt-4.1-mini", default_api_base_url: "https://your-resource-name.openai.azure.com/openai/deployments/your-deployment" },
  { id: "openai_compatible", label: "OpenAI Compatible", default_model: "gpt-4.1-mini", default_api_base_url: "https://your-provider.example.com/v1" },
];

export type LLMConfigStatus = {
  configured: boolean;
  provider: LLMProviderType | null;
  model: string | null;
  api_base_url: string | null;
  enabled: boolean;
  key_id: string | null;
  persisted?: boolean;
  updated_at: string | null;
};

export type LLMChatMessage = {
  role: "system" | "user" | "assistant";
  content: string;
};

export type LLMChatResponse = {
  id: string;
  provider: LLMProviderType;
  model: string;
  messages: LLMChatMessage[];
  content: string | null;
  finish_reason: string | null;
  usage: Record<string, number>;
  status: "success" | "error" | "timeout";
  error: string | null;
  latency_ms: number;
  created_at: string;
};

export async function fetchCredentialStatus(baseUrl: string) {
  return requestJson<CredentialStatus>(`${healthPath(baseUrl)}/api/v1/credentials/status`, {}, 1);
}

export async function fetchCredentialPublicKey(baseUrl: string) {
  return requestJson<{ key_id: string; public_key: string }>(
    `${healthPath(baseUrl)}/api/v1/credentials/public-key`,
    {},
    1,
  );
}

export function pemToDer(pem: string): ArrayBuffer {
  const body = pem.replace(/-----[^-]+-----/g, "").replace(/\s+/g, "");
  const binary = atob(body);
  const buffer = new ArrayBuffer(binary.length);
  const bytes = new Uint8Array(buffer);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return buffer;
}

export function toBase64(bytes: Uint8Array): string {
  let binary = "";
  bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
  return btoa(binary);
}

export async function saveEncryptedCredentials(
  baseUrl: string,
  apiKey: string,
  apiSecret: string,
) {
  const effectiveApiKey = apiKey.trim();
  const effectiveApiSecret = apiSecret.trim();
  if (effectiveApiKey.length < 32 || effectiveApiSecret.length < 32) {
    throw new Error("Binance API Key 和 Secret 都必须是完整凭据（至少 32 字符）");
  }
  const { public_key } = await fetchCredentialPublicKey(baseUrl);
  const key = await crypto.subtle.importKey(
    "spki",
    pemToDer(public_key),
    { name: "RSA-OAEP", hash: "SHA-256" },
    false,
    ["encrypt"],
  );
  const plaintext = new TextEncoder().encode(
    JSON.stringify({ api_key: effectiveApiKey, api_secret: effectiveApiSecret }),
  );
  const ciphertext = await crypto.subtle.encrypt({ name: "RSA-OAEP" }, key, plaintext);
  return requestJson<CredentialStatus>(`${healthPath(baseUrl)}/api/v1/credentials`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ciphertext: toBase64(new Uint8Array(ciphertext)) }),
  });
}

export async function encryptWithBackendPublicKey(
  baseUrl: string,
  payload: Record<string, unknown>,
) {
  const { public_key } = await fetchCredentialPublicKey(baseUrl);
  const key = await crypto.subtle.importKey(
    "spki",
    pemToDer(public_key),
    { name: "RSA-OAEP", hash: "SHA-256" },
    false,
    ["encrypt"],
  );
  const ciphertext = await crypto.subtle.encrypt(
    { name: "RSA-OAEP" },
    key,
    new TextEncoder().encode(JSON.stringify(payload)),
  );
  return toBase64(new Uint8Array(ciphertext));
}

export type RuntimeConfig = Record<string, string | number | boolean | string[] | null>;

export type RuntimeConfigResponse = RuntimeConfig & {
  persisted?: boolean;
  binance_api_key_masked?: string | null;
  llm_api_key_masked?: string | null;
};

export async function fetchRuntimeConfig(baseUrl: string) {
  return requestJson<RuntimeConfigResponse>(`${healthPath(baseUrl)}/api/v1/config`, {}, 1);
}

export type ConfigAuditEntry = {
  id: string;
  changed_by: string;
  changed_fields: string[];
  created_at: string;
};

export async function fetchConfigAudit(baseUrl: string) {
  return requestJson<ConfigAuditEntry[]>(`${healthPath(baseUrl)}/api/v1/config/audit`, {}, 1);
}

export async function saveRuntimeConfig(
  baseUrl: string,
  values: RuntimeConfig,
  secrets?: {
    binanceCredentials?: Record<string, unknown>;
    llmApiKey?: string;
  },
) {
  const body: Record<string, unknown> = { values };
  if (secrets?.binanceCredentials || secrets?.llmApiKey) {
    body.encrypted_binance_credentials = secrets.binanceCredentials
      ? await encryptWithBackendPublicKey(baseUrl, secrets.binanceCredentials)
      : undefined;
    body.encrypted_llm_api_key = secrets.llmApiKey
      ? await encryptWithBackendPublicKey(baseUrl, { api_key: secrets.llmApiKey })
      : undefined;
  }
  return requestJson<RuntimeConfigResponse>(`${healthPath(baseUrl)}/api/v1/config`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, 0);
}

export async function fetchLLMProviders(baseUrl: string) {
  return requestJson<LLMProviderTemplate[]>(`${healthPath(baseUrl)}/api/v1/llm/providers`, {}, 1);
}

export async function fetchLLMPublicKey(baseUrl: string) {
  return requestJson<{ key_id: string; public_key: string }>(
    `${healthPath(baseUrl)}/api/v1/llm/public-key`,
    {},
    1,
  );
}

export async function fetchLLMConfig(baseUrl: string) {
  return requestJson<LLMConfigStatus>(`${healthPath(baseUrl)}/api/v1/llm/config`, {}, 1);
}

async function encryptWithPublicKey(publicKeyPem: string, plaintext: string) {
  const key = await crypto.subtle.importKey(
    "spki",
    pemToDer(publicKeyPem),
    { name: "RSA-OAEP", hash: "SHA-256" },
    false,
    ["encrypt"],
  );
  const ciphertext = await crypto.subtle.encrypt({ name: "RSA-OAEP" }, key, new TextEncoder().encode(plaintext));
  return toBase64(new Uint8Array(ciphertext));
}

export async function saveLLMConfig(
  baseUrl: string,
  config: {
    provider: LLMProviderType;
    model: string;
    api_base_url: string;
    enabled: boolean;
    api_key?: string;
  },
) {
  const { public_key } = await fetchLLMPublicKey(baseUrl);
  return requestJson<LLMConfigStatus>(`${healthPath(baseUrl)}/api/v1/llm/config`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider: config.provider,
      model: config.model,
      api_base_url: config.api_base_url,
      enabled: config.enabled,
      encrypted_api_key: config.api_key ? await encryptWithPublicKey(public_key, JSON.stringify({ api_key: config.api_key })) : undefined,
    }),
  });
}

export async function clearLLMConfig(baseUrl: string) {
  return requestJson<{ cleared: boolean }>(`${healthPath(baseUrl)}/api/v1/llm/config`, {
    method: "DELETE",
  });
}

export async function requestLLMChatCompletion(
  baseUrl: string,
  payload: {
    messages: LLMChatMessage[];
    temperature?: number;
    max_tokens?: number;
    timeout_ms?: number;
  },
) {
  return requestJson<LLMChatResponse>(
    `${healthPath(baseUrl)}/api/v1/llm/chat/completions`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    0,
    45000,
  );
}

export type FutureContractSummary = {
  count: number;
  symbols: string[];
};

export type MarketCandidate = {
  symbol: string;
  last_price: number;
  quote_volume_24h: number;
  price_change_percent: number;
  funding_rate: number;
  momentum_5m: number | null;
  momentum_15m: number | null;
  momentum_1h: number | null;
  volatility_15m: number | null;
  trend_up: boolean | null;
  depth_bid_usd: number | null;
  depth_ask_usd: number | null;
  depth_imbalance: number | null;
  anomaly: boolean;
};

export type LLMAutoDecision = {
  symbol: string;
  action: string;
  notional_usd: number;
  leverage: number;
  confidence: number;
  reason: string;
  invalidation: string;
};

export type AutoScanResponse = {
  scanned_symbols: number;
  candidates: MarketCandidate[];
  decisions: LLMAutoDecision[];
  rejected: Array<Record<string, unknown>>;
  executions: Array<{ decision_id: string; symbol: string; action: string; accepted: boolean; reason?: string }>;
  status: string;
  message: string | null;
};

export async function fetchFuturesUniverse(baseUrl: string) {
  return requestJson<FutureContractSummary>(`${healthPath(baseUrl)}/api/v1/futures/universe`, {}, 1);
}

export async function triggerAutoScan(baseUrl: string, candidateLimit = 30, decisionLimit = 3) {
  return requestJson<AutoScanResponse>(
    `${healthPath(baseUrl)}/api/v1/auto/scan?candidate_limit=${candidateLimit}&decision_limit=${decisionLimit}`,
    { method: "POST" },
    0,
    60000,
  );
}
