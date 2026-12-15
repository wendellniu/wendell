export type DashboardSettings = {
  apiBaseUrl: string;
  paperApiBaseUrl: string;
  exchangeAdapter: string;
  tradingEnvironment: "mainnet" | "testnet";
  binanceBaseUrl: string;
  serviceRefreshIntervalMs: number;
  symbols: string[];
  intervals: string[];
  defaultSymbol: string;
  defaultInterval: string;
  defaultQuantity: string;
  paperBalance: number;
  exchange: string;
  candleLimit: number;
  refreshIntervalMs: number;
  requestCoalescingEnabled: boolean;
  backoffStrategy: "exponential" | "fixed" | "linear";
  baseBackoffMs: number;
  maxBackoffMs: number;
  executionMode: "paper" | "live";
  liveTradingEnabled: boolean;
  liveAutoTradingEnabled: boolean;
  autoTradingEnabled: boolean;
  autoScanEnabled: boolean;
  fullMarketScanEnabled: boolean;
  candidatePoolSize: number;
  autoScanIntervalSeconds: number;
  llmDecisionIntervalSeconds: number;
  notionalCapUsd: number;
  maxOpenPositions: number;
  maxAutoLeverage: number;
  stopLossPercent: number;
  takeProfitPercent: number;
  partialClosePercent: number;
  dailyLossLimitUsd: number;
  minLiquidationDistancePercent: number;
  symbolWhitelist: string[];
  symbolBlacklist: string[];
  killSwitchEnabled: boolean;
  rateLimitPerMinute: number;
  llmProvider: "openai" | "anthropic" | "azure_openai" | "openai_compatible";
  llmModel: string;
  llmApiBaseUrl: string;
  llmEnabled: boolean;
  llmTimeoutMs: number;
  llmTemperature: number;
  llmMaxTokens: number;
  llmReasoningMaxTokens: number;
  llmResponseParseStrategy: "json_extract" | "strict_json" | "reasoning_content";
  llmAutoPromptTemplate: string;
};

export const SETTINGS_STORAGE_KEY = "quant-dashboard-settings";

export const DEFAULT_SETTINGS: DashboardSettings = {
  apiBaseUrl: "/api/v1",
  paperApiBaseUrl: "/paper/api/v1",
  exchangeAdapter: "binance_futures",
  tradingEnvironment: "mainnet",
  binanceBaseUrl: "https://fapi.binance.com",
  serviceRefreshIntervalMs: 5000,
  symbols: ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"],
  intervals: ["1m", "5m", "15m", "1h", "4h", "1d"],
  defaultSymbol: "BTCUSDT",
  defaultInterval: "1m",
  defaultQuantity: "0.001",
  paperBalance: 10000,
  exchange: "binance",
  candleLimit: 180,
  refreshIntervalMs: 5000,
  requestCoalescingEnabled: true,
  backoffStrategy: "exponential",
  baseBackoffMs: 500,
  maxBackoffMs: 10000,
  executionMode: "paper",
  liveTradingEnabled: false,
  liveAutoTradingEnabled: false,
  autoTradingEnabled: false,
  autoScanEnabled: true,
  fullMarketScanEnabled: true,
  candidatePoolSize: 20,
  autoScanIntervalSeconds: 60,
  llmDecisionIntervalSeconds: 15,
  notionalCapUsd: 50,
  maxOpenPositions: 2,
  maxAutoLeverage: 3,
  stopLossPercent: 1.5,
  takeProfitPercent: 3,
  partialClosePercent: 50,
  dailyLossLimitUsd: 100,
  minLiquidationDistancePercent: 3,
  symbolWhitelist: [],
  symbolBlacklist: [],
  killSwitchEnabled: false,
  rateLimitPerMinute: 120,
  llmProvider: "openai_compatible",
  llmModel: "gpt-4.1-mini",
  llmApiBaseUrl: "https://api.openai.com/v1",
  llmEnabled: true,
  llmTimeoutMs: 30000,
  llmTemperature: 0.2,
  llmMaxTokens: 1024,
  llmReasoningMaxTokens: 2048,
  llmResponseParseStrategy: "json_extract",
  llmAutoPromptTemplate: "You are a cautious Binance Futures trading decision engine. Return only one JSON object.",
};

export function parseList(value: string): string[] {
  return value
    .split(/[\n,]/)
    .map((item) => item.trim().toUpperCase())
    .filter(Boolean);
}

export function parseIntervalList(value: string): string[] {
  return value
    .split(/[\n,]/)
    .map((item) => item.trim().toLowerCase())
    .filter(Boolean);
}

export function normalizeBaseUrl(value: string): string {
  return value.trim().replace(/\/$/, "");
}

export function loadSettings(): DashboardSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    const parsed = JSON.parse(raw) as Partial<DashboardSettings>;
    return {
      ...DEFAULT_SETTINGS,
      ...parsed,
      symbols: parsed.symbols?.length ? parsed.symbols : DEFAULT_SETTINGS.symbols,
      intervals: parsed.intervals?.length ? parsed.intervals : DEFAULT_SETTINGS.intervals,
      symbolWhitelist: parsed.symbolWhitelist ?? [],
      symbolBlacklist: parsed.symbolBlacklist ?? [],
    };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function saveSettings(settings: DashboardSettings) {
  localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(settings));
}

export function validateSettings(settings: DashboardSettings): Record<string, string> {
  const errors: Record<string, string> = {};
  const urlLike = (value: string) => value.startsWith("/") || /^https?:\/\//i.test(value);
  if (!urlLike(settings.apiBaseUrl)) errors.apiBaseUrl = "主 API 必须是相对路径或 http(s) URL";
  if (!urlLike(settings.paperApiBaseUrl)) errors.paperApiBaseUrl = "Paper API 必须是相对路径或 http(s) URL";
  if (!/^https?:\/\//i.test(settings.binanceBaseUrl)) errors.binanceBaseUrl = "交易所地址必须是 http(s) URL";
  if (!settings.symbols.length) errors.symbols = "至少配置一个交易对";
  else if (!settings.symbols.every((item) => /^[A-Z0-9]+$/.test(item))) errors.symbols = "交易对只能包含字母和数字";
  if (!settings.symbols.includes(settings.defaultSymbol)) errors.defaultSymbol = "默认交易对必须在列表中";
  if (!settings.intervals.length) errors.intervals = "至少配置一个周期";
  if (!settings.intervals.includes(settings.defaultInterval)) errors.defaultInterval = "默认周期必须在列表中";
  if (settings.candleLimit < 10 || settings.candleLimit > 500) errors.candleLimit = "K 线数量范围为 10–500";
  if (settings.refreshIntervalMs < 500 || settings.refreshIntervalMs > 300000) errors.refreshIntervalMs = "刷新范围为 500–300000ms";
  if (settings.rateLimitPerMinute < 1 || settings.rateLimitPerMinute > 2400) errors.rateLimitPerMinute = "限频范围为 1–2400";
  if (settings.maxBackoffMs < settings.baseBackoffMs) errors.maxBackoffMs = "最大退避不能小于基础退避";
  if (settings.executionMode === "live" && !settings.liveTradingEnabled) errors.executionMode = "实盘模式必须显式开启实盘开关";
  if (settings.liveAutoTradingEnabled && !settings.liveTradingEnabled) errors.liveAutoTradingEnabled = "Live 自动交易必须先开启实盘";
  if (settings.candidatePoolSize < 1 || settings.candidatePoolSize > 200) errors.candidatePoolSize = "候选池范围为 1–200";
  if (settings.autoScanIntervalSeconds < 10 || settings.autoScanIntervalSeconds > 86400) errors.autoScanIntervalSeconds = "扫描间隔范围为 10–86400 秒";
  if (settings.llmDecisionIntervalSeconds < 5 || settings.llmDecisionIntervalSeconds > 86400) errors.llmDecisionIntervalSeconds = "决策间隔范围为 5–86400 秒";
  if (settings.notionalCapUsd <= 0 || settings.notionalCapUsd > 10000) errors.notionalCapUsd = "名义上限必须大于 0 且不超过 10000";
  if (settings.maxOpenPositions < 1 || settings.maxOpenPositions > 20) errors.maxOpenPositions = "仓位数量范围为 1–20";
  if (settings.maxAutoLeverage < 1 || settings.maxAutoLeverage > 25) errors.maxAutoLeverage = "杠杆范围为 1–25x";
  if (settings.stopLossPercent <= 0 || settings.stopLossPercent > 50) errors.stopLossPercent = "止损比例为 0–50%";
  if (settings.takeProfitPercent <= 0 || settings.takeProfitPercent > 100) errors.takeProfitPercent = "止盈比例为 0–100%";
  if (settings.partialClosePercent <= 0 || settings.partialClosePercent > 100) errors.partialClosePercent = "部分平仓比例为 0–100%";
  if (settings.dailyLossLimitUsd <= 0) errors.dailyLossLimitUsd = "每日亏损上限必须大于 0";
  if (settings.minLiquidationDistancePercent <= 0 || settings.minLiquidationDistancePercent > 100) errors.minLiquidationDistancePercent = "风险距离比例为 0–100%";
  if (settings.paperBalance <= 0) errors.paperBalance = "Paper 资金必须大于 0";
  if (!settings.llmModel.trim()) errors.llmModel = "请填写模型名称";
  if (!/^https?:\/\//i.test(settings.llmApiBaseUrl)) errors.llmApiBaseUrl = "LLM API 地址必须是 http(s) URL";
  if (settings.llmTimeoutMs < 1000 || settings.llmTimeoutMs > 120000) errors.llmTimeoutMs = "超时范围为 1000–120000ms";
  if (settings.llmTemperature < 0 || settings.llmTemperature > 2) errors.llmTemperature = "Temperature 范围为 0–2";
  if (settings.llmMaxTokens < 1 || settings.llmMaxTokens > 128000) errors.llmMaxTokens = "Max Tokens 范围为 1–128000";
  if (!settings.llmAutoPromptTemplate.trim()) errors.llmAutoPromptTemplate = "决策 Prompt 不能为空";
  return errors;
}

type RuntimeConfigLike = Record<string, unknown>;

function runtimeText(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

function runtimeNumber(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function runtimeBoolean(value: unknown): boolean | undefined {
  return typeof value === "boolean" ? value : undefined;
}

function runtimeList(value: unknown): string[] | undefined {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : undefined;
}

export function mapRuntimeConfig(remote: RuntimeConfigLike, local: DashboardSettings): DashboardSettings {
  return {
    ...local,
    apiBaseUrl: runtimeText(remote.main_backend_api_base_url) ?? local.apiBaseUrl,
    paperApiBaseUrl: runtimeText(remote.paper_backend_api_base_url) ?? local.paperApiBaseUrl,
    exchangeAdapter: runtimeText(remote.exchange_adapter) ?? local.exchangeAdapter,
    tradingEnvironment: runtimeText(remote.trading_environment) === "testnet" ? "testnet" : "mainnet",
    binanceBaseUrl: runtimeText(remote.binance_base_url) ?? local.binanceBaseUrl,
    serviceRefreshIntervalMs: runtimeNumber(remote.service_refresh_interval_ms) ?? local.serviceRefreshIntervalMs,
    symbols: runtimeList(remote.symbols) ?? local.symbols,
    intervals: runtimeList(remote.intervals) ?? local.intervals,
    defaultSymbol: runtimeText(remote.default_symbol) ?? local.defaultSymbol,
    defaultInterval: runtimeText(remote.candle_default_interval) ?? local.defaultInterval,
    candleLimit: runtimeNumber(remote.candle_limit) ?? local.candleLimit,
    rateLimitPerMinute: runtimeNumber(remote.rate_limit_per_minute) ?? local.rateLimitPerMinute,
    requestCoalescingEnabled: runtimeBoolean(remote.request_coalescing_enabled) ?? local.requestCoalescingEnabled,
    backoffStrategy: runtimeText(remote.backoff_strategy) === "fixed" ? "fixed" : runtimeText(remote.backoff_strategy) === "linear" ? "linear" : "exponential",
    baseBackoffMs: runtimeNumber(remote.base_backoff_ms) ?? local.baseBackoffMs,
    maxBackoffMs: runtimeNumber(remote.max_backoff_ms) ?? local.maxBackoffMs,
    executionMode: runtimeText(remote.execution_mode) === "live" ? "live" : "paper",
    liveTradingEnabled: runtimeBoolean(remote.live_trading_enabled) ?? local.liveTradingEnabled,
    liveAutoTradingEnabled: runtimeBoolean(remote.live_auto_trading_enabled) ?? local.liveAutoTradingEnabled,
    autoTradingEnabled: runtimeBoolean(remote.auto_trading_enabled) ?? local.autoTradingEnabled,
    autoScanEnabled: runtimeBoolean(remote.auto_scan_enabled) ?? local.autoScanEnabled,
    fullMarketScanEnabled: runtimeBoolean(remote.full_market_scan_enabled) ?? local.fullMarketScanEnabled,
    candidatePoolSize: runtimeNumber(remote.candidate_pool_size) ?? local.candidatePoolSize,
    autoScanIntervalSeconds: runtimeNumber(remote.auto_scan_interval_seconds) ?? local.autoScanIntervalSeconds,
    llmDecisionIntervalSeconds: runtimeNumber(remote.llm_decision_interval_seconds) ?? local.llmDecisionIntervalSeconds,
    notionalCapUsd: runtimeNumber(remote.max_auto_notional_usd) ?? local.notionalCapUsd,
    maxOpenPositions: runtimeNumber(remote.max_auto_positions) ?? local.maxOpenPositions,
    maxAutoLeverage: runtimeNumber(remote.max_auto_leverage) ?? local.maxAutoLeverage,
    stopLossPercent: runtimeNumber(remote.stop_loss_percent) ?? local.stopLossPercent,
    takeProfitPercent: runtimeNumber(remote.take_profit_percent) ?? local.takeProfitPercent,
    partialClosePercent: runtimeNumber(remote.partial_close_percent) ?? local.partialClosePercent,
    dailyLossLimitUsd: runtimeNumber(remote.daily_loss_limit_usd) ?? local.dailyLossLimitUsd,
    minLiquidationDistancePercent: runtimeNumber(remote.min_liquidation_distance_percent) ?? local.minLiquidationDistancePercent,
    symbolWhitelist: runtimeList(remote.symbol_whitelist) ?? local.symbolWhitelist,
    symbolBlacklist: runtimeList(remote.symbol_blacklist) ?? local.symbolBlacklist,
    killSwitchEnabled: runtimeBoolean(remote.kill_switch_enabled) ?? local.killSwitchEnabled,
    paperBalance: runtimeNumber(remote.paper_initial_balance) ?? local.paperBalance,
    llmProvider: runtimeText(remote.llm_provider) === "openai" ? "openai" : runtimeText(remote.llm_provider) === "anthropic" ? "anthropic" : runtimeText(remote.llm_provider) === "azure_openai" ? "azure_openai" : "openai_compatible",
    llmModel: runtimeText(remote.llm_model) ?? local.llmModel,
    llmApiBaseUrl: runtimeText(remote.llm_api_base_url) ?? local.llmApiBaseUrl,
    llmEnabled: runtimeBoolean(remote.llm_enabled) ?? local.llmEnabled,
    llmTimeoutMs: runtimeNumber(remote.llm_timeout_ms) ?? local.llmTimeoutMs,
    llmTemperature: runtimeNumber(remote.llm_temperature) ?? local.llmTemperature,
    llmMaxTokens: runtimeNumber(remote.llm_max_tokens) ?? local.llmMaxTokens,
    llmReasoningMaxTokens: runtimeNumber(remote.llm_reasoning_max_tokens) ?? local.llmReasoningMaxTokens,
    llmResponseParseStrategy: runtimeText(remote.llm_response_parse_strategy) === "strict_json" ? "strict_json" : runtimeText(remote.llm_response_parse_strategy) === "reasoning_content" ? "reasoning_content" : "json_extract",
    llmAutoPromptTemplate: runtimeText(remote.llm_auto_prompt_template) ?? local.llmAutoPromptTemplate,
  } as DashboardSettings;
}
