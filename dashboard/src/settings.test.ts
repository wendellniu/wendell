import { describe, expect, it } from "vitest";
import { DEFAULT_SETTINGS, mapRuntimeConfig, parseIntervalList, validateSettings } from "./settings";

describe("parseIntervalList", () => {
  it("preserves Binance interval casing", () => {
    expect(parseIntervalList("1m, 5M, 15m, 1H, 4h, 1D")).toEqual(["1m", "5m", "15m", "1h", "4h", "1d"]);
  });
});

describe("config defaults", () => {
  it("uses safe trading defaults", () => {
    expect(DEFAULT_SETTINGS.executionMode).toBe("paper");
    expect(DEFAULT_SETTINGS.liveTradingEnabled).toBe(false);
    expect(DEFAULT_SETTINGS.liveAutoTradingEnabled).toBe(false);
    expect(DEFAULT_SETTINGS.autoTradingEnabled).toBe(false);
    expect(DEFAULT_SETTINGS.killSwitchEnabled).toBe(false);
    expect(DEFAULT_SETTINGS.notionalCapUsd).toBe(50);
    expect(DEFAULT_SETTINGS.maxOpenPositions).toBe(2);
  });
});

describe("validateSettings", () => {
  it("accepts the default configuration", () => {
    expect(validateSettings(DEFAULT_SETTINGS)).toEqual({});
  });

  it("blocks live mode without explicit arming", () => {
    const errors = validateSettings({ ...DEFAULT_SETTINGS, executionMode: "live" });
    expect(errors.executionMode).toContain("实盘");
  });

  it("blocks a default symbol outside the symbol list", () => {
    const errors = validateSettings({ ...DEFAULT_SETTINGS, defaultSymbol: "NOPEUSDT" });
    expect(errors.defaultSymbol).toBeTruthy();
  });

  it("validates risk boundaries", () => {
    const errors = validateSettings({
      ...DEFAULT_SETTINGS,
      notionalCapUsd: 0,
      maxOpenPositions: 0,
      maxAutoLeverage: 30,
      stopLossPercent: 0,
    });
    expect(Object.keys(errors)).toEqual(
      expect.arrayContaining(["notionalCapUsd", "maxOpenPositions", "maxAutoLeverage", "stopLossPercent"]),
    );
  });
});

describe("mapRuntimeConfig", () => {
  it("maps persisted snake_case backend values", () => {
    const next = mapRuntimeConfig({
      execution_mode: "paper",
      live_trading_enabled: false,
      auto_trading_enabled: false,
      max_auto_notional_usd: 50,
      max_auto_positions: 2,
      symbol_whitelist: ["BTCUSDT"],
      symbol_blacklist: ["BADUSDT"],
      symbols: ["BTCUSDT"],
      intervals: ["1m"],
      candle_default_interval: "1m",
    }, DEFAULT_SETTINGS);
    expect(next.executionMode).toBe("paper");
    expect(next.liveTradingEnabled).toBe(false);
    expect(next.autoTradingEnabled).toBe(false);
    expect(next.notionalCapUsd).toBe(50);
    expect(next.maxOpenPositions).toBe(2);
    expect(next.symbolWhitelist).toEqual(["BTCUSDT"]);
    expect(next.symbolBlacklist).toEqual(["BADUSDT"]);
    expect(next.symbols).toEqual(["BTCUSDT"]);
    expect(next.intervals).toEqual(["1m"]);
    expect(next.defaultInterval).toBe("1m");
  });
});
