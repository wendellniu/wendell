export type DashboardSettings = {
  apiBaseUrl: string;
  paperApiBaseUrl: string;
  symbols: string[];
  intervals: string[];
  defaultSymbol: string;
  defaultInterval: string;
  defaultQuantity: string;
  paperBalance: number;
  exchange: string;
  candleLimit: number;
  refreshIntervalMs: number;
  notionalCapUsd: number;
  maxOpenPositions: number;
  rateLimitPerMinute: number;
  /** 使用内置稳定模拟数据，无需后端即可展示完整监控面板。 */
  mockMode: boolean;
};

export const SETTINGS_STORAGE_KEY = "quant-dashboard-settings";

export const DEFAULT_SETTINGS: DashboardSettings = {
  apiBaseUrl: "/api/v1",
  paperApiBaseUrl: "/paper/api/v1",
  symbols: ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"],
  intervals: ["1m", "5m", "15m", "1h", "4h", "1d"],
  defaultSymbol: "BTCUSDT",
  defaultInterval: "1m",
  defaultQuantity: "0.001",
  paperBalance: 10000,
  exchange: "binance",
  candleLimit: 180,
  refreshIntervalMs: 5000,
  notionalCapUsd: 50,
  maxOpenPositions: 2,
  rateLimitPerMinute: 30,
  mockMode: true,
};

export function parseList(value: string): string[] {
  return value
    .split(/[\n,]/)
    .map((item) => item.trim())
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
      mockMode: typeof parsed.mockMode === "boolean" ? parsed.mockMode : DEFAULT_SETTINGS.mockMode,
    };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function saveSettings(settings: DashboardSettings) {
  localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(settings));
}
