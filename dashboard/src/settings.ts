export type DashboardSettings = {
  apiBaseUrl: string;
  paperApiBaseUrl: string;
  exchange: "binance";
  symbols: string[];
  intervals: string[];
  defaultSymbol: string;
  defaultInterval: string;
  defaultQuantity: string;
  candleLimit: number;
  refreshIntervalMs: number;
  paperBalance: number;
  notionalCapUsd: number;
  maxOpenPositions: number;
  rateLimitPerMinute: number;
};

const SETTINGS_KEY = "quant-dashboard-settings";

export const DEFAULT_SETTINGS: DashboardSettings = {
  apiBaseUrl: "http://127.0.0.1:41000",
  paperApiBaseUrl: "http://127.0.0.1:41010",
  exchange: "binance",
  symbols: ["BTCUSDT", "ETHUSDT", "SOLUSDT"],
  intervals: ["1m", "5m", "15m", "1h", "4h", "1d"],
  defaultSymbol: "BTCUSDT",
  defaultInterval: "15m",
  defaultQuantity: "0.001",
  candleLimit: 180,
  refreshIntervalMs: 10000,
  paperBalance: 10000,
  notionalCapUsd: 50,
  maxOpenPositions: 2,
  rateLimitPerMinute: 120,
};

export function parseList(value: string, fallback: string[] = []): string[] {
  const parsed = value
    .split(",")
    .map((item) => item.trim().toUpperCase())
    .filter(Boolean);
  return parsed.length ? parsed : fallback;
}

export function normalizeBaseUrl(value: string): string {
  try {
    const url = new URL(value.trim());
    url.search = "";
    url.hash = "";
    return url.toString().replace(/\/$/, "");
  } catch {
    return DEFAULT_SETTINGS.apiBaseUrl;
  }
}

export function loadSettings(): DashboardSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    const parsed = JSON.parse(raw) as Partial<DashboardSettings>;
    return {
      ...DEFAULT_SETTINGS,
      ...parsed,
      apiBaseUrl: normalizeBaseUrl(parsed.apiBaseUrl ?? DEFAULT_SETTINGS.apiBaseUrl),
      paperApiBaseUrl: normalizeBaseUrl(parsed.paperApiBaseUrl ?? DEFAULT_SETTINGS.paperApiBaseUrl),
      symbols: Array.isArray(parsed.symbols) && parsed.symbols.length ? parsed.symbols : DEFAULT_SETTINGS.symbols,
      intervals: Array.isArray(parsed.intervals) && parsed.intervals.length ? parsed.intervals : DEFAULT_SETTINGS.intervals,
    };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function saveSettings(settings: DashboardSettings): void {
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
}
