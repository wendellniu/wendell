import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import {
  cancelOrder,
  fetchCandles,
  fetchHealth,
  fetchOrderFills,
  fetchOrders,
  fetchPaperAccountSummary,
  fetchLiveAccountSummary,
  fetchPaperPositions,
  fetchPaperRiskEvents,
  fetchCredentialStatus,
  fetchFuturesUniverse,
  saveEncryptedCredentials,
  fetchLLMProviders,
  fetchLLMConfig,
  saveLLMConfig,
  clearLLMConfig,
  requestLLMChatCompletion,
  LOCAL_LLM_PROVIDERS,
  fetchRiskEvents,
  fetchSignals,
  fetchStrategies,
  queryOrder,
  submitOrder,
  submitPaperOrder,
  triggerAutoScan,
  type Candle,
  type Health,
  type OrderAction,
  type OrderFill,
  type OrderState,
  type PaperAccountSummary,
  type LiveAccountSummary,
  type PaperOrderResponse,
  type PaperPosition,
  type PaperRiskEvent,
  type CredentialStatus,
  type FutureContractSummary,
  type LLMConfigStatus,
  type LLMChatResponse,
  type LLMProviderTemplate,
  type LLMProviderType,
  type AutoScanResponse,
  type RiskEvent,
  type Signal,
  type StrategyState,
} from "./api";
import {
  DEFAULT_SETTINGS,
  loadSettings,
  normalizeBaseUrl,
  parseList,
  saveSettings,
  type DashboardSettings,
} from "./settings";
import { LIVE_MAX_NOTIONAL_USDT, resolveOrderQuantity } from "./trading";

type LoadState<T> =
  | { state: "loading" }
  | { state: "empty"; message?: string }
  | { state: "error"; message: string }
  | { state: "ready"; data: T };

type Side = "buy" | "sell";
type OrderType = "limit" | "market";
type ExecutionMode = "paper" | "live";
type BottomTab = "orders" | "fills" | "signals" | "risks" | "paper_positions" | "paper_risks" | "llm" | "logs";
type LogEntry = { time: string; level: "info" | "error"; message: string };
type PendingOrder = { side: Side; type: OrderType; quantity: string; price: string };

function formatDate(value: string) {
  const parsed = /^\d+$/.test(value) ? new Date(Number(value)) : new Date(value);
  return Number.isNaN(parsed.getTime())
    ? "—"
    : parsed.toLocaleString("zh-CN", { hour12: false });
}

function number(value: string | null | undefined) {
  if (!value) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString("zh-CN", { maximumFractionDigits: 8 }) : value;
}

function errorMessage(error: unknown, fallback = "请求失败") {
  return error instanceof Error ? error.message : fallback;
}

function LoadBlock({ state, empty = "暂无数据" }: { state: "loading" | "empty"; empty?: string }) {
  return (
    <div className="flex h-full min-h-24 items-center justify-center text-sm text-zinc-500">
      {state === "loading" ? "加载中..." : empty}
    </div>
  );
}

function Card({ title, children, className = "" }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section className={`flex min-h-0 flex-col rounded-lg border border-zinc-800 bg-zinc-900/80 ${className}`}>
      <header className="flex h-10 shrink-0 items-center border-b border-zinc-800 px-3 text-sm font-medium text-zinc-300">
        <span>{title}</span>
      </header>
      <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
    </section>
  );
}

function DataTable({ headings, children }: { headings: string[]; children: ReactNode }) {
  return (
    <table className="w-full text-left text-xs">
      <thead className="sticky top-0 bg-zinc-900 text-zinc-500">
        <tr className="h-8">
          {headings.map((heading) => <th key={heading} className="px-3 font-medium">{heading}</th>)}
        </tr>
      </thead>
      <tbody className="divide-y divide-zinc-800/70 text-zinc-200">{children}</tbody>
    </table>
  );
}

function formatAmount(value: string | number) {
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? parsed.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : "—";
}

function formatSignedPercent(value: string | number) {
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? `${parsed >= 0 ? "+" : ""}${(parsed * 100).toFixed(2)}%`
    : "—";
}

function AccountMetric({ label, value, hint, tone = "default" }: {
  label: string;
  value: string;
  hint?: string;
  tone?: "default" | "positive" | "negative";
}) {
  const valueClass = tone === "positive"
    ? "text-emerald-400"
    : tone === "negative"
      ? "text-rose-400"
      : "text-zinc-100";
  return (
    <div className="min-w-0 rounded-lg border border-zinc-800 bg-zinc-900/70 px-3 py-2">
      <p className="truncate text-[11px] uppercase tracking-wide text-zinc-500">{label}</p>
      <p className={`mt-1 truncate text-lg font-semibold tabular-nums ${valueClass}`}>{value}</p>
      {hint && <p className="mt-0.5 truncate text-[11px] text-zinc-500">{hint}</p>}
    </div>
  );
}

function AccountBar({
  paper,
  live,
}: {
  paper: LoadState<PaperAccountSummary>;
  live: LoadState<LiveAccountSummary>;
}) {
  const paperReturn = paper.state === "ready" ? Number(paper.data.total_return_rate) : 0;
  const liveReturn = live.state === "ready" ? Number(live.data.unrealized_return_rate) : 0;
  const livePnl = live.state === "ready" ? Number(live.data.unrealized_pnl) : 0;
  const liveDisabled = live.state === "ready" && !live.data.configured;
  const liveAmount = live.state === "ready" && live.data.configured ? formatAmount : () => "—";
  const liveReturnTone = !liveDisabled && live.state === "ready" && liveReturn > 0 ? "positive" : !liveDisabled && live.state === "ready" && liveReturn < 0 ? "negative" : "default";
  const paperReturnTone = paper.state === "ready" && paperReturn > 0 ? "positive" : paper.state === "ready" && paperReturn < 0 ? "negative" : "default";
  const liveHint = live.state === "ready" && !live.data.configured
    ? live.data.reason ?? "Live 已禁用"
    : live.state === "ready"
    ? "USDT · 实时刷新"
    : live.state === "error" && live.message.includes("credentials")
      ? "未配置凭据"
      : live.state === "error" && /Invalid API-key|API-key, IP|permissions/i.test(live.message)
        ? "Binance 拒绝访问：请开启合约权限并放行当前出口 IP"
      : live.state === "error"
        ? live.message
        : "等待凭据";

  return (
    <div className="shrink-0 border-b border-zinc-800 bg-zinc-950/95 px-3 py-2">
      <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-3">
        <section className="rounded-xl border border-zinc-800 bg-zinc-900/80 p-3">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className={`h-2 w-2 rounded-full ${liveDisabled ? "bg-zinc-600" : "bg-amber-400"}`} />
              <span className="text-sm font-semibold text-zinc-100">实盘账户</span>
            </div>
            <span className="text-[11px] text-zinc-500">{liveHint}</span>
          </div>
          <div className={`grid grid-cols-5 gap-2 ${liveDisabled ? "opacity-55" : ""}`}>
            <AccountMetric label="余额" value={liveDisabled ? "—" : liveAmount(live.state === "ready" ? live.data.wallet_balance : 0)} hint={liveDisabled ? "Live 未启用" : "Wallet Balance"} />
            <AccountMetric label="未实现收益率" value={liveDisabled ? "—" : formatSignedPercent(liveReturn)} tone={liveReturnTone} hint={liveDisabled ? "Live 未启用" : "Unrealized ROI"} />
            <AccountMetric label="未实现盈亏" value={liveDisabled ? "—" : liveAmount(livePnl)} hint={liveDisabled ? "Live 未启用" : "USDT"} />
            <AccountMetric label="可用余额" value={liveDisabled ? "—" : liveAmount(live.state === "ready" ? live.data.available_balance : 0)} hint={liveDisabled ? "Live 未启用" : "Available"} />
            <AccountMetric label="占用保证金" value={liveDisabled ? "—" : liveAmount(live.state === "ready" ? live.data.initial_margin : 0)} hint={liveDisabled ? "Live 未启用" : "Initial Margin"} />
          </div>
        </section>

        <section className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-emerald-400" />
              <span className="text-sm font-semibold text-zinc-100">模拟账户</span>
            </div>
            <span className="text-[11px] text-zinc-500">{paper.state === "ready" ? "Paper Trading" : paper.state === "error" ? "离线" : "加载中"}</span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            <AccountMetric label="余额" value={paper.state === "ready" ? formatAmount(paper.data.balance) : "—"} hint="USDT" />
            <AccountMetric label="收益率" value={paper.state === "ready" ? formatSignedPercent(paperReturn) : "—"} tone={paperReturnTone} hint="Total Return" />
            <AccountMetric label="模式" value="Paper" hint="默认锁定" />
          </div>
        </section>
      </div>
    </div>
  );
}

export default function App() {
  const [settings, setSettings] = useState<DashboardSettings>(loadSettings);
  const [showSettings, setShowSettings] = useState(false);
  const [draftSettings, setDraftSettings] = useState<DashboardSettings>(settings);
  const [symbolsText, setSymbolsText] = useState(settings.symbols.join(", "));
  const [intervalsText, setIntervalsText] = useState(settings.intervals.join(", "));
  const [health, setHealth] = useState<LoadState<Health>>({ state: "loading" });
  const [candles, setCandles] = useState<LoadState<Candle[]>>({ state: "loading" });
  const [strategies, setStrategies] = useState<LoadState<StrategyState[]>>({ state: "empty" });
  const [signals, setSignals] = useState<LoadState<Signal[]>>({ state: "empty" });
  const [risks, setRisks] = useState<LoadState<RiskEvent[]>>({ state: "empty" });
  const [orders, setOrders] = useState<LoadState<OrderState[]>>({ state: "empty" });
  const [fills, setFills] = useState<LoadState<OrderFill[]>>({ state: "empty" });
  const [paperAccount, setPaperAccount] = useState<LoadState<PaperAccountSummary>>({ state: "loading" });
  const [liveAccount, setLiveAccount] = useState<LoadState<LiveAccountSummary>>({ state: "empty" });
  const [paperPositions, setPaperPositions] = useState<LoadState<PaperPosition[]>>({ state: "empty" });
  const [paperRisks, setPaperRisks] = useState<LoadState<PaperRiskEvent[]>>({ state: "empty" });
  const [symbol, setSymbol] = useState(settings.defaultSymbol);
  const [interval, setInterval] = useState(settings.defaultInterval);
  const [favorites, setFavorites] = useState<string[]>(["BTCUSDT", "ETHUSDT"]);
  const [side, setSide] = useState<Side>("buy");
  const [orderType, setOrderType] = useState<OrderType>("limit");
  const [executionMode, setExecutionMode] = useState<ExecutionMode>("paper");
  const [liveArmed, setLiveArmed] = useState(false);
  const [quantity, setQuantity] = useState(settings.defaultQuantity);
  const [price, setPrice] = useState("");
  const [percentage, setPercentage] = useState(1);
  const [pendingOrder, setPendingOrder] = useState<PendingOrder | null>(null);
  const [order, setOrder] = useState<LoadState<OrderState>>({ state: "empty" });
  const [paperOrder, setPaperOrder] = useState<LoadState<PaperOrderResponse>>({ state: "empty" });
  const [orderId, setOrderId] = useState("");
  const [bottomTab, setBottomTab] = useState<BottomTab>("orders");
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");
  const [credentialStatus, setCredentialStatus] = useState<LoadState<CredentialStatus>>({ state: "empty" });
  const [llmStatus, setLLMStatus] = useState<LoadState<LLMConfigStatus>>({ state: "empty" });
  const [llmProviders, setLLMProviders] = useState<LLMProviderTemplate[]>([]);
  const [llmProvider, setLLMProvider] = useState<LLMProviderType>("openai_compatible");
  const [llmModel, setLLMModel] = useState("gpt-4.1-mini");
  const [llmApiBaseUrl, setLLMApiBaseUrl] = useState("https://api.openai.com/v1");
  const [llmApiKey, setLLMApiKey] = useState("");
  const [llmEnabled, setLLMEnabled] = useState(true);
  const [llmPrompt, setLLMPrompt] = useState("分析当前 BTCUSDT 短周期趋势，给出操作建议和风险提示。");
  const [llmTemperature, setLLMTemperature] = useState(0.2);
  const [llmMaxTokens, setLLMMaxTokens] = useState(1024);
  const [llmChatLoading, setLLMChatLoading] = useState(false);
  const [llmChatResult, setLLMChatResult] = useState<LLMChatResponse | null>(null);
  const [llmChatError, setLLMChatError] = useState<string | null>(null);
  const [selectedCandleTime, setSelectedCandleTime] = useState<number | null>(null);
  const [showAlerts, setShowAlerts] = useState(false);
  const [universe, setUniverse] = useState<LoadState<FutureContractSummary>>({ state: "loading" });
  const [autoScan, setAutoScan] = useState<LoadState<AutoScanResponse>>({ state: "empty" });
  const [autoScanLoading, setAutoScanLoading] = useState(false);

  const chartContainerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const fitKeyRef = useRef("");
  const candlesReady = candles.state === "ready";

  const appendLog = useCallback((level: LogEntry["level"], message: string) => {
    setLogs((current) => [{ time: new Date().toISOString(), level, message }, ...current].slice(0, 100));
  }, []);

  useEffect(() => {
    saveSettings(settings);
  }, [settings]);

  useEffect(() => {
    if (!candlesReady || !chartContainerRef.current || chartRef.current) return;
    const chart = createChart(chartContainerRef.current, {
      layout: { background: { color: "transparent" }, textColor: "#a1a1aa" },
      grid: { vertLines: { color: "#27272a" }, horzLines: { color: "#27272a" } },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: "#3f3f46" },
      timeScale: { borderColor: "#3f3f46", timeVisible: true },
    });
    chart.subscribeClick((param) => {
      const time = Number(param.time);
      if (Number.isFinite(time)) setSelectedCandleTime(time);
    });
    candleSeriesRef.current = chart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#ef4444",
      borderUpColor: "#10b981",
      borderDownColor: "#ef4444",
      wickUpColor: "#10b981",
      wickDownColor: "#ef4444",
    });
    volumeSeriesRef.current = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volumeSeriesRef.current.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });
    chartRef.current = chart;
    const observer = new ResizeObserver(() => chart.applyOptions({
      width: chartContainerRef.current?.clientWidth,
      height: chartContainerRef.current?.clientHeight,
    }));
    observer.observe(chartContainerRef.current);
    return () => {
      observer.disconnect();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
    };
  }, [candlesReady]);

  const loadList = useCallback(async <T,>(
    set: (value: LoadState<T[]>) => void,
    load: () => Promise<T[]>,
    label: string,
  ) => {
    try {
      const data = await load();
      set(data.length ? { state: "ready", data } : { state: "empty" });
      return data;
    } catch (error) {
      const status = (error as { status?: number }).status;
      set(status === 404 ? { state: "empty", message: "当前后端未提供该接口" } : { state: "error", message: errorMessage(error) });
      if (status !== 404) appendLog("error", `${label}加载失败：${errorMessage(error)}`);
      return [];
    }
  }, [appendLog]);

  const loadFills = useCallback(async (currentSettings: DashboardSettings, rows: OrderState[]) => {
    setFills({ state: "loading" });
    try {
      const responses = await Promise.all(rows.slice(0, 50).map(async (row) => {
        try {
          return await fetchOrderFills(currentSettings.apiBaseUrl, currentSettings.exchange, row.order_id);
        } catch (error) {
          const status = (error as { status?: number }).status;
          if (status === 404) return [];
          throw error;
        }
      }));
      const data = responses.flat();
      setFills(data.length ? { state: "ready", data } : { state: "empty" });
    } catch (error) {
      setFills({ state: "error", message: errorMessage(error) });
      appendLog("error", `成交加载失败：${errorMessage(error)}`);
    }
  }, [appendLog]);

  const refreshCandles = useCallback(async (currentSettings: DashboardSettings, selectedSymbol: string, selectedInterval: string) => {
    try {
      const data = await fetchCandles(currentSettings.apiBaseUrl, selectedSymbol, selectedInterval, currentSettings.candleLimit);
      setCandles(data.length ? { state: "ready", data } : { state: "empty", message: "后端未返回 K 线数据" });
    } catch (error) {
      setCandles({ state: "error", message: errorMessage(error) });
      appendLog("error", `行情请求失败：${errorMessage(error)}`);
    }
  }, [appendLog]);

  useEffect(() => {
    if (candles.state !== "ready" || !candleSeriesRef.current || !volumeSeriesRef.current) return;
    const sorted = [...candles.data].sort((a, b) => Number(a.open_time) - Number(b.open_time));
    candleSeriesRef.current.setData(
      sorted.map((item) => ({
        time: (Number(item.open_time) / 1000) as UTCTimestamp,
        open: Number(item.open),
        high: Number(item.high),
        low: Number(item.low),
        close: Number(item.close),
      })),
    );
    volumeSeriesRef.current.setData(
      sorted.map((item) => ({
        time: (Number(item.open_time) / 1000) as UTCTimestamp,
        value: Number(item.volume),
        color: Number(item.close) >= Number(item.open) ? "#10b98166" : "#ef444466",
      })),
    );
    const fitKey = `${symbol}-${interval}`;
    if (fitKeyRef.current !== fitKey) {
      chartRef.current?.timeScale().fitContent();
      fitKeyRef.current = fitKey;
    }
  }, [candles, interval, symbol]);

  const loadAll = useCallback(async (
    currentSettings: DashboardSettings,
    selectedSymbol: string,
    selectedInterval: string,
    preserve = false,
  ) => {
    const baseUrl = currentSettings.apiBaseUrl;
    if (!preserve) {
      setHealth({ state: "loading" });
      setCandles({ state: "loading" });
      setStrategies({ state: "empty" });
      setSignals({ state: "empty" });
      setRisks({ state: "empty" });
      setOrders({ state: "empty" });
      setFills({ state: "empty" });
      setPaperAccount({ state: "loading" });
      setPaperPositions({ state: "empty" });
      setPaperRisks({ state: "empty" });
    }
    try {
      setHealth({ state: "ready", data: await fetchHealth(baseUrl) });
    } catch (error) {
      setHealth({ state: "error", message: errorMessage(error) });
      appendLog("error", `健康检查失败：${errorMessage(error)}`);
    }
    try {
      const data = await fetchCandles(baseUrl, selectedSymbol, selectedInterval, currentSettings.candleLimit);
      setCandles(data.length ? { state: "ready", data } : { state: "empty", message: "后端未返回 K 线数据" });
    } catch (error) {
      setCandles({ state: "error", message: errorMessage(error) });
      appendLog("error", `行情请求失败：${errorMessage(error)}`);
    }
    const [, , , orderRows] = await Promise.all([
      loadList(setStrategies, () => fetchStrategies(baseUrl), "策略"),
      loadList(setSignals, () => fetchSignals(baseUrl), "信号"),
      loadList(setRisks, () => fetchRiskEvents(baseUrl), "风控"),
      loadList(setOrders, () => fetchOrders(baseUrl, currentSettings.exchange, selectedSymbol), "订单"),
      loadList(setPaperPositions, () => fetchPaperPositions(currentSettings.paperApiBaseUrl), "Paper 持仓"),
      loadList(setPaperRisks, () => fetchPaperRiskEvents(currentSettings.paperApiBaseUrl), "Paper 风控"),
    ]);
    await loadFills(currentSettings, orderRows ?? []);
    try {
      setPaperAccount({ state: "ready", data: await fetchPaperAccountSummary(currentSettings.paperApiBaseUrl) });
    } catch (error) {
      setPaperAccount({ state: "error", message: errorMessage(error) });
      appendLog("error", `Paper 账户加载失败：${errorMessage(error)}`);
    }
  }, [appendLog, loadFills, loadList]);

  useEffect(() => {
    void loadAll(settings, symbol, interval);
  }, [loadAll, settings]);

  useEffect(() => {
    void (async () => {
      setCredentialStatus({ state: "loading" });
      try {
        setCredentialStatus({ state: "ready", data: await fetchCredentialStatus(settings.apiBaseUrl) });
      } catch (error) {
        const status = (error as { status?: number }).status;
        setCredentialStatus(status === 404 ? { state: "empty" } : { state: "error", message: errorMessage(error) });
        if (status !== 404) appendLog("error", `凭据状态加载失败：${errorMessage(error)}`);
      }
    })();
  }, [appendLog, settings.apiBaseUrl]);

  useEffect(() => {
    let cancelled = false;
    let cooldownUntilMs = 0;
    const loadLiveAccount = async () => {
      if (Date.now() < cooldownUntilMs) return;
      try {
        const data = await fetchLiveAccountSummary(settings.apiBaseUrl);
        cooldownUntilMs = 0;
        if (!cancelled) setLiveAccount({ state: "ready", data });
      } catch (error) {
        cooldownUntilMs = Date.now() + 30_000;
        if (!cancelled) setLiveAccount({ state: "error", message: errorMessage(error) });
      }
    };
    void loadLiveAccount();
    if (settings.refreshIntervalMs <= 0) {
      return () => {
        cancelled = true;
      };
    }
    const timer = window.setInterval(() => {
      void loadLiveAccount();
    }, settings.refreshIntervalMs);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [settings.apiBaseUrl, settings.refreshIntervalMs]);

  useEffect(() => {
    void (async () => {
      try {
        setLLMProviders(await fetchLLMProviders(settings.apiBaseUrl));
      } catch {
        setLLMProviders(LOCAL_LLM_PROVIDERS);
      }
    })();
  }, [appendLog, settings.apiBaseUrl]);

  useEffect(() => {
    void (async () => {
      setUniverse({ state: "loading" });
      try {
        setUniverse({ state: "ready", data: await fetchFuturesUniverse(settings.apiBaseUrl) });
      } catch (error) {
        setUniverse({ state: "error", message: errorMessage(error) });
      }
    })();
  }, [settings.apiBaseUrl]);

  useEffect(() => {
    void (async () => {
      setLLMStatus({ state: "loading" });
      try {
        setLLMStatus({ state: "ready", data: await fetchLLMConfig(settings.apiBaseUrl) });
      } catch (error) {
        setLLMStatus({ state: "error", message: errorMessage(error) });
        appendLog("error", `LLM 配置状态加载失败：${errorMessage(error)}`);
      }
    })();
  }, [appendLog, settings.apiBaseUrl]);

  useEffect(() => {
    void refreshCandles(settings, symbol, interval);
  }, [refreshCandles, settings, symbol, interval]);

  useEffect(() => {
    if (settings.refreshIntervalMs <= 0) return;
    const timer = window.setInterval(() => {
      void refreshCandles(settings, symbol, interval);
    }, settings.refreshIntervalMs);
    return () => window.clearInterval(timer);
  }, [refreshCandles, settings, symbol, interval]);

  useEffect(() => {
    if (settings.refreshIntervalMs <= 0) return;
    const timer = window.setInterval(() => {
      void loadAll(settings, symbol, interval, true);
    }, settings.refreshIntervalMs);
    return () => window.clearInterval(timer);
  }, [loadAll, settings, symbol, interval]);

  const selectedCandle = candles.state === "ready" && selectedCandleTime !== null
    ? candles.data.find((item) => Math.floor(Number(item.open_time) / 1000) === selectedCandleTime) ?? null
    : null;
  const latest = candles.state === "ready" ? candles.data.at(-1) : undefined;
  const previous = candles.state === "ready" ? candles.data.at(-2) : undefined;
  const changePercent = useMemo(() => {
    if (!latest || !previous) return 0;
    const open = Number(previous.close);
    return open ? ((Number(latest.close) - open) / open) * 100 : 0;
  }, [latest, previous]);
  const unitPrice = orderType === "limit" ? Number(price || latest?.close || 0) : Number(latest?.close || 0);
  const estimate = unitPrice * Number(quantity || 0);
  const liveAvailableBalance = liveAccount.state === "ready"
    ? Number(liveAccount.data.available_balance)
    : Number.NaN;
  const orderSizing = resolveOrderQuantity({
    mode: executionMode,
    availableBalance: liveAvailableBalance,
    leverage: 1,
    price: unitPrice,
    fraction: percentage,
  });
  const displayQuantity = executionMode === "live"
    ? (orderSizing ? String(orderSizing.quantity) : "")
    : quantity;
  const displayEstimate = executionMode === "live" && orderSizing
    ? orderSizing.notional ?? 0
    : estimate;
  const healthText = health.state === "ready" ? `${health.data.status} · ${health.data.environment}` : health.state === "error" ? "离线" : "检测中";
  const connected = health.state === "ready";
  const alertCount = [health, candles, strategies, signals, risks, orders, fills, order, paperAccount, paperPositions, paperRisks].filter((item) => item.state === "error").length;

  const executeOrder = useCallback(async (request: PendingOrder) => {
    if (executionMode === "paper") {
      setPaperOrder({ state: "loading" });
      try {
        const response = await submitPaperOrder(settings.paperApiBaseUrl, {
          symbol,
          side: request.side === "buy" ? "long" : "short",
          notional: estimate.toFixed(2),
          leverage: "1",
          candles: candles.state === "ready" ? candles.data.map((item) => ({
            symbol: item.symbol,
            interval,
            open_time: item.open_time,
            open: item.open,
            high: item.high,
            low: item.low,
            close: item.close,
            volume: item.volume,
            closed: item.closed,
          })) : [],
        });
        setPaperOrder({ state: "ready", data: response });
        appendLog("info", `Paper 下单成功：${response.position.side.toUpperCase()} ${symbol} ${response.position.notional}`);
        const [summary, positions] = await Promise.all([
          fetchPaperAccountSummary(settings.paperApiBaseUrl),
          fetchPaperPositions(settings.paperApiBaseUrl),
        ]);
        setPaperAccount({ state: "ready", data: summary });
        setPaperPositions(positions.length ? { state: "ready", data: positions } : { state: "empty" });
      } catch (error) {
        setPaperOrder({ state: "error", message: errorMessage(error) });
        appendLog("error", `Paper 下单失败：${errorMessage(error)}`);
      } finally {
        setPendingOrder(null);
      }
      return;
    }
    setOrder({ state: "loading" });
    try {
      const data = await submitOrder(settings.apiBaseUrl, {
        exchange: settings.exchange,
        symbol,
        side: request.side,
        order_type: request.type,
        quantity: displayQuantity,
        price: request.type === "limit" ? request.price : undefined,
      });
      setOrder({ state: "ready", data });
      appendLog("info", `下单成功：${request.side.toUpperCase()} ${symbol} ${displayQuantity}`);
    } catch (error) {
      setOrder({ state: "error", message: errorMessage(error) });
      appendLog("error", `下单失败：${errorMessage(error)}`);
    } finally {
      setPendingOrder(null);
    }
  }, [
    appendLog,
    candles,
    displayQuantity,
    executionMode,
    estimate,
    interval,
    settings.apiBaseUrl,
    settings.exchange,
    settings.paperApiBaseUrl,
    symbol,
  ]);

  const runOrderControl = useCallback(async (action: OrderAction) => {
    setOrder({ state: "loading" });
    try {
      const data = action === "cancel" ? await cancelOrder(settings.apiBaseUrl, settings.exchange, orderId) : await queryOrder(settings.apiBaseUrl, settings.exchange, orderId);
      setOrder({ state: "ready", data });
      appendLog("info", `订单${action === "cancel" ? "撤回" : "查询"}成功：${orderId}`);
    } catch (error) {
      setOrder({ state: "error", message: errorMessage(error) });
      appendLog("error", `订单${action === "cancel" ? "撤回" : "查询"}失败：${errorMessage(error)}`);
    }
  }, [appendLog, orderId, settings.exchange, settings.apiBaseUrl]);

  const marketRows = settings.symbols.map((item) => {
    const rows = item === symbol && candles.state === "ready" ? candles.data : [];
    const row = rows.at(-1);
    return { symbol: item, price: row ? Number(row.close) : null, favorite: favorites.includes(item) };
  });

  const submitLLMChat = useCallback(async () => {
    if (!llmPrompt.trim()) return;
    setLLMChatLoading(true);
    setLLMChatError(null);
    setLLMChatResult(null);
    const messages = [{ role: "user" as const, content: llmPrompt.trim() }];
    try {
      const result = await requestLLMChatCompletion(settings.apiBaseUrl, {
        messages,
        temperature: llmTemperature,
        max_tokens: llmMaxTokens,
        timeout_ms: 45000,
      });
      setLLMChatResult(result);
      appendLog("info", `LLM 调用成功：${result.model} · ${result.latency_ms}ms`);
    } catch (error) {
      const message = errorMessage(error);
      setLLMChatError(message);
      appendLog("error", `LLM 调用失败：${message}`);
    } finally {
      setLLMChatLoading(false);
    }
  }, [appendLog, llmMaxTokens, llmPrompt, llmTemperature, settings.apiBaseUrl]);

  const runAutoScan = useCallback(async () => {
    setAutoScanLoading(true);
    setAutoScan({ state: "loading" });
    try {
      const result = await triggerAutoScan(settings.apiBaseUrl, 30, 3);
      setAutoScan({ state: "ready", data: result });
      appendLog(result.status === "ok" ? "info" : "error", `全市场扫描：${result.status}`);
    } catch (error) {
      const message = errorMessage(error);
      setAutoScan({ state: "error", message });
      appendLog("error", `全市场扫描失败：${message}`);
    } finally {
      setAutoScanLoading(false);
    }
  }, [appendLog, settings.apiBaseUrl]);

  return (
    <div className="flex h-screen min-w-[1180px] flex-col bg-zinc-950 text-zinc-100">
      <header className="relative flex h-14 shrink-0 items-center justify-between border-b border-zinc-800 bg-zinc-900 px-4">
        <div className="flex items-center gap-4">
          <span className="text-lg font-semibold tracking-wide">QUANT TERMINAL</span>
          <span className={`flex items-center gap-2 rounded-md px-2 py-1 text-xs ${connected ? "bg-emerald-500/10 text-emerald-300" : "bg-rose-500/10 text-rose-300"}`}>
            <span className={`h-2 w-2 rounded-full ${connected ? "bg-emerald-400" : "bg-rose-400"}`} />
            {healthText}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={() => setShowAlerts((current) => !current)} className={`rounded-md px-2 py-1 text-xs ${alertCount ? "bg-amber-500/15 text-amber-300" : "bg-zinc-800 text-zinc-300"}`}>
            告警 {alertCount}
          </button>
          <button type="button" onClick={() => {
            setDraftSettings(settings);
            setSymbolsText(settings.symbols.join(", "));
            setIntervalsText(settings.intervals.join(", "));
            setShowSettings(true);
          }} className="h-8 rounded-md bg-zinc-800 px-3 text-xs">设置</button>
          <button type="button" onClick={() => void refreshCandles(settings, symbol, interval)} className="h-8 rounded-md bg-zinc-800 px-3 text-xs">刷新</button>
        </div>
        {showAlerts && (
          <div className="absolute right-3 top-12 z-30 w-80 rounded-lg border border-zinc-700 bg-zinc-900 p-3 text-xs shadow-xl">
            {alertCount === 0 ? "当前没有请求错误。" : [health, candles, strategies, signals, risks, orders, fills, order, paperAccount, paperPositions, paperRisks].map((item, index) => item.state === "error" && <p key={index} className="text-rose-300">{item.message}</p>)}
          </div>
        )}
      </header>

      <AccountBar paper={paperAccount} live={liveAccount} />

      <main className="grid min-h-0 flex-1 grid-cols-[260px_minmax(0,1fr)_310px] gap-2 p-2">
        <Card title="市场">
          <div className="h-full overflow-auto">
            {marketRows.map((row) => (
              <button key={row.symbol} type="button" onClick={() => setSymbol(row.symbol)} className={`flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-zinc-800 ${row.symbol === symbol ? "bg-zinc-800" : ""}`}>
                <span className="flex items-center gap-2">
                  <span aria-hidden onClick={(event) => {
                    event.stopPropagation();
                    setFavorites((current) => current.includes(row.symbol) ? current.filter((item) => item !== row.symbol) : [...current, row.symbol]);
                  }} className="cursor-pointer text-xs">{row.favorite ? "★" : "☆"}</span>
                  {row.symbol}
                </span>
                <span className="text-xs text-zinc-400">{row.price ? row.price.toLocaleString("zh-CN", { maximumFractionDigits: 2 }) : "—"}</span>
              </button>
            ))}
          </div>
        </Card>

        <div className="grid min-h-0 grid-rows-[minmax(0,1fr)_auto] gap-2">
          <div className="flex min-h-0 flex-col rounded-lg border border-zinc-800 bg-zinc-900/80">
            <div className="flex h-11 shrink-0 items-center justify-between border-b border-zinc-800 px-3">
              <div className="flex items-center gap-3 text-sm">
                <span className="font-semibold">{symbol}</span>
                <span className="font-medium">{latest ? Number(latest.close).toLocaleString("zh-CN", { maximumFractionDigits: 2 }) : "—"}</span>
                <span className={changePercent >= 0 ? "text-emerald-400" : "text-rose-400"}>{changePercent >= 0 ? "+" : ""}{changePercent.toFixed(2)}%</span>
              </div>
              <div className="flex items-center gap-1">
                {settings.intervals.map((item) => (
                  <button key={item} type="button" onClick={() => setInterval(item)} className={`rounded px-2 py-1 text-xs ${interval === item ? "bg-sky-600 text-white" : "text-zinc-400 hover:bg-zinc-800"}`}>{item}</button>
                ))}
              </div>
            </div>
            {candles.state === "ready" ? (
              <div className="relative min-h-0 flex-1">
                <div ref={chartContainerRef} className="h-full w-full" />
                {selectedCandle && (() => {
                  const open = Number(selectedCandle.open);
                  const close = Number(selectedCandle.close);
                  const high = Number(selectedCandle.high);
                  const low = Number(selectedCandle.low);
                  const volume = Number(selectedCandle.volume);
                  const change = close - open;
                  const changePercent = open !== 0 ? (change / open) * 100 : 0;
                  const amplitude = low !== 0 ? ((high - low) / low) * 100 : 0;
                  const averagePrice = volume !== 0 ? Number(selectedCandle.quote_volume) / volume : 0;
                  const buyRatio = volume !== 0 ? (Number(selectedCandle.taker_buy_volume) / volume) * 100 : 0;
                  return (
                  <div className="absolute left-3 top-3 z-10 w-72 rounded-lg border border-zinc-700 bg-black/85 p-3 text-xs shadow-xl">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">{selectedCandle.symbol} · {selectedCandle.interval} · {selectedCandle.exchange}</span>
                      <button type="button" className="rounded bg-zinc-800 px-2 py-0.5 text-zinc-400" onClick={() => setSelectedCandleTime(null)}>关闭</button>
                    </div>
                    <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-zinc-400">
                      <dt>时间</dt><dd>{formatDate(selectedCandle.open_time)}</dd>
                      <dt>开</dt><dd>{number(selectedCandle.open)}</dd>
                      <dt>高</dt><dd>{number(selectedCandle.high)}</dd>
                      <dt>低</dt><dd>{number(selectedCandle.low)}</dd>
                      <dt>收</dt><dd>{number(selectedCandle.close)}</dd>
                      <dt>涨跌幅</dt><dd className={change >= 0 ? "text-emerald-400" : "text-rose-400"}>{changePercent.toFixed(2)}%</dd>
                      <dt>振幅</dt><dd>{amplitude.toFixed(2)}%</dd>
                      <dt>成交量</dt><dd>{number(selectedCandle.volume)}</dd>
                      <dt>成交额</dt><dd>{number(selectedCandle.quote_volume)}</dd>
                      <dt>均价</dt><dd>{Number.isFinite(averagePrice) ? averagePrice.toLocaleString("zh-CN", { maximumFractionDigits: 8 }) : "—"}</dd>
                      <dt>成交笔数</dt><dd>{selectedCandle.trades}</dd>
                      <dt>主动买量</dt><dd>{number(selectedCandle.taker_buy_volume)}</dd>
                      <dt>主动买额</dt><dd>{number(selectedCandle.taker_buy_quote_volume)}</dd>
                      <dt>主动买占比</dt><dd>{buyRatio.toFixed(2)}%</dd>
                      <dt>状态</dt><dd>{selectedCandle.closed ? "已收盘" : "未收盘"}</dd>
                    </dl>
                  </div>
                  );
                })()}
              </div>
            ) : candles.state === "error" ? (
              <div className="flex flex-1 items-center justify-center text-sm text-rose-300">{candles.message}</div>
            ) : (
              <LoadBlock state={candles.state} empty={candles.state === "empty" ? candles.message : undefined} />
            )}
          </div>

          <section className="h-56 overflow-hidden rounded-lg border border-zinc-800 bg-zinc-900/80">
            <div className="flex h-9 items-center gap-1 border-b border-zinc-800 px-2 text-xs">
              {([["orders", "订单"], ["fills", "成交"], ["signals", "信号"], ["risks", "风险"], ["paper_positions", "Paper 持仓"], ["paper_risks", "Paper 风控"], ["llm", "模型"], ["logs", "日志"]] as [BottomTab, string][]).map(([key, label]) => (
                <button key={key} type="button" onClick={() => setBottomTab(key)} className={`rounded px-2 py-1 ${bottomTab === key ? "bg-zinc-800 text-white" : "text-zinc-400"}`}>{label}</button>
              ))}
            </div>
            <div className="h-[calc(100%-2.25rem)] overflow-auto">
              {bottomTab === "orders" && (orders.state === "ready" ? (
                <DataTable headings={["订单 ID", "状态", "数量", "均价", "原因"]}>
                  {orders.data.map((item) => (
                    <tr key={item.order_id}>
                      <td className="break-all px-3 py-2">{item.order_id}</td><td className="px-3 py-2">{item.status}</td><td className="px-3 py-2">{number(item.filled_quantity)}</td><td className="px-3 py-2">{number(item.average_fill_price)}</td><td className="px-3 py-2">{item.reason ?? "—"}</td>
                    </tr>
                  ))}
                </DataTable>
              ) : orders.state === "error" ? <p className="p-3 text-xs text-rose-300">{orders.message}</p> : <LoadBlock state={orders.state} empty={orders.state === "empty" ? orders.message : undefined} />)}
              {bottomTab === "fills" && (fills.state === "ready" ? (
                <DataTable headings={["时间", "订单 ID", "数量", "价格", "手续费", "资产", "成交 ID"]}>
                  {fills.data.map((item) => (
                    <tr key={item.id}>
                      <td className="px-3 py-2">{formatDate(item.executed_at)}</td>
                      <td className="break-all px-3 py-2">{item.order_id}</td>
                      <td className="px-3 py-2">{number(item.quantity)}</td>
                      <td className="px-3 py-2">{number(item.price)}</td>
                      <td className="px-3 py-2">{number(item.commission)}</td>
                      <td className="px-3 py-2">{item.commission_asset ?? "—"}</td>
                      <td className="break-all px-3 py-2">{item.exchange_trade_id ?? "—"}</td>
                    </tr>
                  ))}
                </DataTable>
              ) : fills.state === "error" ? <p className="p-3 text-xs text-rose-300">{fills.message}</p> : <LoadBlock state={fills.state} empty={fills.state === "empty" ? "当前没有成交记录" : undefined} />)}
              {bottomTab === "signals" && (signals.state === "ready" ? (
                <DataTable headings={["时间", "策略", "交易对", "动作", "原因"]}>
                  {signals.data.map((item, index) => (
                    <tr key={`${item.created_at}-${index}`}><td className="px-3 py-2">{formatDate(item.created_at)}</td><td className="px-3 py-2">{item.strategy_id}</td><td className="px-3 py-2">{item.symbol}</td><td className="px-3 py-2">{item.action}</td><td className="px-3 py-2">{item.reason}</td></tr>
                  ))}
                </DataTable>
              ) : signals.state === "error" ? <p className="p-3 text-xs text-rose-300">{signals.message}</p> : <LoadBlock state={signals.state} empty={signals.state === "empty" ? signals.message : undefined} />)}
              {bottomTab === "risks" && (risks.state === "ready" ? (
                <DataTable headings={["时间", "级别", "规则", "信息"]}>
                  {risks.data.map((item) => (
                    <tr key={item.id}><td className="px-3 py-2">{formatDate(item.created_at)}</td><td className="px-3 py-2">{item.level}</td><td className="px-3 py-2">{item.rule}</td><td className="px-3 py-2">{item.message}</td></tr>
                  ))}
                </DataTable>
              ) : risks.state === "error" ? <p className="p-3 text-xs text-rose-300">{risks.message}</p> : <LoadBlock state={risks.state} empty={risks.state === "empty" ? risks.message : undefined} />)}
              {bottomTab === "paper_positions" && (paperPositions.state === "ready" ? paperPositions.data.filter((item) => item.status === "open").length > 0 ? (
                <DataTable headings={["交易对", "方向", "数量", "名义", "杠杆", "保证金", "开仓价", "现价", "已实现盈亏"]}>
                  {paperPositions.data.filter((item) => item.status === "open").map((item) => (
                    <tr key={item.position_id}>
                      <td className="px-3 py-2">{item.symbol}</td>
                      <td className="px-3 py-2">{item.side}</td>
                      <td className="px-3 py-2">{number(item.quantity)}</td>
                      <td className="px-3 py-2">{number(item.notional)}</td>
                      <td className="px-3 py-2">{number(item.leverage)}x</td>
                      <td className="px-3 py-2">{number(item.margin_used)}</td>
                      <td className="px-3 py-2">{number(item.entry_price)}</td>
                      <td className="px-3 py-2">{number(item.last_price)}</td>
                      <td className="px-3 py-2">{number(item.realized_pnl)}</td>
                    </tr>
                  ))}
                </DataTable>
              ) : (
                <LoadBlock state="empty" empty="当前没有开放仓位" />
              ) : paperPositions.state === "error" ? <p className="p-3 text-xs text-rose-300">{paperPositions.message}</p> : <LoadBlock state={paperPositions.state} empty={paperPositions.state === "empty" ? paperPositions.message : undefined} />)}
              {bottomTab === "paper_risks" && (paperRisks.state === "ready" ? (
                <DataTable headings={["时间", "动作", "交易对", "结果", "原因", "延迟"]}>
                  {paperRisks.data.map((item) => (
                    <tr key={item.request_id}>
                      <td className="px-3 py-2">{formatDate(item.created_at)}</td>
                      <td className="px-3 py-2">{item.action}</td>
                      <td className="px-3 py-2">{item.symbol}</td>
                      <td className="px-3 py-2">{item.accepted ? "通过" : "拒绝"}</td>
                      <td className="px-3 py-2">{item.reason ?? "—"}</td>
                      <td className="px-3 py-2">{item.latency_ms.toFixed(3)}ms</td>
                    </tr>
                  ))}
                </DataTable>
              ) : paperRisks.state === "error" ? <p className="p-3 text-xs text-rose-300">{paperRisks.message}</p> : <LoadBlock state={paperRisks.state} empty={paperRisks.state === "empty" ? paperRisks.message : undefined} />)}
              {bottomTab === "llm" && (
                <div className="grid h-full grid-cols-1 gap-2 p-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-zinc-400">
                      {universe.state === "ready" ? `全市场 ${universe.data.count} 个 USDT 合约` : "全市场合约加载中"}
                    </div>
                    <button type="button" className="h-8 rounded bg-emerald-600 px-3 text-xs font-medium text-white disabled:opacity-50" disabled={autoScanLoading} onClick={() => void runAutoScan()}>
                      {autoScanLoading ? "扫描中..." : "全市场扫描"}
                    </button>
                  </div>
                  {autoScan.state === "ready" && (
                    <div className="rounded border border-zinc-800 bg-zinc-950 p-2">
                      <div className="text-zinc-500">
                        扫描 {autoScan.data.scanned_symbols} · 候选 {autoScan.data.candidates.length} · 决策 {autoScan.data.decisions.length} · 执行 {autoScan.data.executions?.length ?? 0}
                      </div>
                      {autoScan.data.decisions.map((decision, index) => (
                        <div key={`${decision.symbol}-${index}`} className="mt-2 border-t border-zinc-800 pt-2">
                          <div className="flex justify-between text-zinc-500">
                            <span>{decision.symbol} · {decision.action}</span>
                            <span>置信度 {(decision.confidence * 100).toFixed(0)}%</span>
                          </div>
                          <p className="mt-1 text-zinc-300">{decision.reason}</p>
                          <p className="mt-1 text-amber-300">失效：{decision.invalidation}</p>
                          <p className="mt-1 text-zinc-500">建议 {decision.notional_usd} USD · {decision.leverage}x</p>
                        </div>
                      ))}
                      {autoScan.data.status !== "ok" && <p className="mt-2 text-amber-300">{autoScan.data.message ?? autoScan.data.status}</p>}
                    </div>
                  )}
                  {autoScan.state === "error" && <p className="text-rose-300">{autoScan.message}</p>}
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-zinc-400">
                      {llmStatus.state === "ready" && llmStatus.data.configured
                        ? `${llmStatus.data.provider} · ${llmStatus.data.model}`
                        : "LLM 未配置"}
                    </div>
                    <button type="button" className="h-8 rounded bg-sky-600 px-3 text-xs font-medium text-white disabled:opacity-50" disabled={llmChatLoading || !llmPrompt.trim() || (llmStatus.state === "ready" && (!llmStatus.data.configured || !llmStatus.data.enabled))} onClick={() => void submitLLMChat()}>
                      {llmChatLoading ? "调用中..." : "生成分析"}
                    </button>
                  </div>
                  <textarea className="h-16 resize-none rounded border border-zinc-700 bg-zinc-950 px-2 py-1" value={llmPrompt} onChange={(event) => setLLMPrompt(event.target.value)} placeholder="输入分析要求" />
                  <div className="grid grid-cols-4 gap-2">
                    <label className="col-span-2 text-zinc-400">
                      <span className="mb-1 block">Temperature</span>
                      <input type="number" min={0} max={2} step={0.1} className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={llmTemperature} onChange={(event) => setLLMTemperature(Number(event.target.value))} />
                    </label>
                    <label className="col-span-2 text-zinc-400">
                      <span className="mb-1 block">Max Tokens</span>
                      <input type="number" min={1} max={128000} className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={llmMaxTokens} onChange={(event) => setLLMMaxTokens(Number(event.target.value))} />
                    </label>
                  </div>
                  {llmChatLoading && (
                    <div className="rounded bg-sky-500/10 px-2 py-1 text-sky-300">正在请求模型，最长等待 45 秒...</div>
                  )}
                  {llmChatError && (
                    <div className="rounded bg-rose-500/10 px-2 py-1 text-rose-300">{llmChatError}</div>
                  )}
                  {llmChatResult && (
                    <div className="rounded border border-zinc-800 bg-zinc-950 p-2">
                      <div className="flex justify-between text-zinc-500">
                        <span>{llmChatResult.provider} · {llmChatResult.model}</span>
                        <span>{llmChatResult.latency_ms}ms</span>
                      </div>
                      <p className="mt-1 whitespace-pre-wrap text-zinc-200">{llmChatResult.content ?? "模型未返回内容"}</p>
                      <p className="mt-2 text-zinc-500">
                        Tokens {llmChatResult.usage.total_tokens ?? "—"} · Finish {llmChatResult.finish_reason ?? "—"}
                      </p>
                    </div>
                  )}
                </div>
              )}
              {bottomTab === "logs" && (
                <div className="p-2 font-mono text-xs">
                  {logs.length === 0 ? <p className="py-6 text-center text-zinc-500">暂无日志</p> : logs.map((entry, index) => (
                    <p key={`${entry.time}-${index}`} className={entry.level === "error" ? "text-rose-300" : "text-zinc-400"}>{formatDate(entry.time)} · {entry.message}</p>
                  ))}
                </div>
              )}
            </div>
          </section>
        </div>

        <div className="grid min-h-0 grid-rows-[auto_auto_auto_minmax(0,1fr)] gap-2">
          <Card title="下单">
            <div className="grid grid-cols-2 gap-2 p-3">
              {(["paper", "live"] as ExecutionMode[]).map((item) => (
                <button key={item} type="button" disabled={item === "live" && !liveArmed} onClick={() => setExecutionMode(item)} className={`h-7 rounded text-xs ${executionMode === item ? (item === "paper" ? "bg-emerald-600 text-white" : "bg-rose-600 text-white") : "bg-zinc-800 text-zinc-400 disabled:opacity-50"}`}>{item === "paper" ? "Paper" : "实盘"}</button>
              ))}
              <label className="col-span-2 flex items-center gap-2 text-xs text-zinc-400">
                <input type="checkbox" checked={liveArmed} onChange={(event) => {
                  setLiveArmed(event.target.checked);
                  if (!event.target.checked) setExecutionMode("paper");
                }} />
                显式开启实盘（默认关闭）
              </label>
              {executionMode === "paper" && (
                <p className="col-span-2 rounded bg-emerald-500/10 px-2 py-1 text-xs text-emerald-300">Paper 模式：默认锁定，按名义金额模拟。</p>
              )}
              {executionMode === "live" && (
                <p className="col-span-2 rounded bg-rose-500/10 px-2 py-1 text-xs text-rose-300">实盘模式已显式开启，请核对价格与数量。</p>
              )}
              {(["buy", "sell"] as Side[]).map((item) => (
                <button key={item} type="button" onClick={() => setSide(item)} className={`h-8 rounded text-sm font-medium ${side === item ? (item === "buy" ? "bg-emerald-600 text-white" : "bg-rose-600 text-white") : "bg-zinc-800 text-zinc-400"}`}>{item === "buy" ? "买入" : "卖出"}</button>
              ))}
              {(["limit", "market"] as OrderType[]).map((item) => (
                <button key={item} type="button" onClick={() => setOrderType(item)} className={`h-7 rounded text-xs ${orderType === item ? "bg-zinc-700 text-white" : "bg-zinc-800 text-zinc-400"}`}>{item === "limit" ? "限价" : "市价"}</button>
              ))}
              <label className="col-span-2 text-xs text-zinc-400">
                <span className="mb-1 block">价格 {orderType === "market" && "（市价自动填充）"}</span>
                <input disabled={orderType === "market"} className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2 text-sm disabled:opacity-50" value={orderType === "market" ? "" : price} onChange={(event) => setPrice(event.target.value)} placeholder={latest?.close ?? "0"} />
              </label>
              <label className="col-span-2 text-xs text-zinc-400">
                <span className="mb-1 block">数量</span>
                <input
                  className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2 text-sm"
                  value={displayQuantity}
                  onChange={(event) => setQuantity(event.target.value)}
                  readOnly={executionMode === "live"}
                />
              </label>
              <div className="col-span-2 grid grid-cols-4 gap-1">
                {[0.1, 0.25, 0.5, 1].map((ratio) => (
                  <button
                    key={ratio}
                    type="button"
                    className={`h-7 rounded bg-zinc-800 text-xs ${executionMode === "live" && percentage === ratio ? "bg-zinc-600 text-white" : ""}`}
                    onClick={() => setPercentage(ratio)}
                  >{ratio * 100}%</button>
                ))}
              </div>
              <p className="col-span-2 text-xs text-zinc-400">
                预估名义金额：<span className="text-zinc-200">{displayEstimate.toLocaleString("zh-CN", { maximumFractionDigits: 2 })} USDT</span>
                {executionMode === "live" && orderSizing?.truncated && (
                  <span className="ml-2 text-amber-400">已按 {LIVE_MAX_NOTIONAL_USDT} USDT 名义上限截断</span>
                )}
              </p>
              <button type="button" className={`col-span-2 h-9 rounded text-sm font-semibold ${side === "buy" ? "bg-emerald-600" : "bg-rose-600"}`} onClick={() => setPendingOrder({ side, type: orderType, quantity: displayQuantity, price })}>确认 {executionMode === "paper" ? "Paper" : "实盘"} {side === "buy" ? "买入" : "卖出"}</button>
              {executionMode === "paper" && paperOrder.state === "ready" && (
                <p className="col-span-2 rounded bg-emerald-500/10 px-2 py-1 text-xs text-emerald-300">
                  Paper 仓位 {paperOrder.data.position.position_id.slice(0, 8)} · {paperOrder.data.position.side} · {paperOrder.data.position.notional} USDT
                </p>
              )}
              {executionMode === "paper" && paperOrder.state === "error" && (
                <p className="col-span-2 rounded bg-rose-500/10 px-2 py-1 text-xs text-rose-300">{paperOrder.message}</p>
              )}
              {executionMode === "live" && order.state === "ready" && <p className="col-span-2 rounded bg-emerald-500/10 px-2 py-1 text-xs text-emerald-300">订单 {order.data.status} · {order.data.order_id}</p>}
              {order.state === "error" && <p className="col-span-2 rounded bg-rose-500/10 px-2 py-1 text-xs text-rose-300">{order.message}</p>}
            </div>
          </Card>

          <Card title="撤单 / 查询">
            <form className="flex gap-2 p-3" onSubmit={(event) => { event.preventDefault(); void runOrderControl("query"); }}>
              <input className="h-8 min-w-0 flex-1 rounded border border-zinc-700 bg-zinc-950 px-2 text-xs" value={orderId} onChange={(event) => setOrderId(event.target.value)} placeholder="订单 ID" />
              <button type="submit" className="h-8 rounded bg-zinc-800 px-2 text-xs">查询</button>
              <button type="button" className="h-8 rounded bg-amber-600 px-2 text-xs" onClick={() => void runOrderControl("cancel")}>撤单</button>
            </form>
          </Card>

          <Card title="策略状态">
            <div className="h-full overflow-auto p-2 text-xs">
              {strategies.state === "ready" ? strategies.data.map((item) => (
                <div key={item.id} className="mb-2 rounded border border-zinc-800 p-2">
                  <div className="flex justify-between"><span className="font-medium">{item.name}</span><span className={item.status === "running" ? "text-emerald-400" : "text-zinc-400"}>{item.status}</span></div>
                  <p className="mt-1 text-zinc-400">{item.symbol}</p>
                  <p className="text-zinc-500">{Object.entries(item.parameters ?? {}).map(([key, value]) => `${key}=${value}`).join(" · ")}</p>
                </div>
              )) : strategies.state === "error" ? <p className="p-3 text-xs text-rose-300">{strategies.message}</p> : <LoadBlock state={strategies.state} empty={strategies.state === "empty" ? strategies.message : undefined} />}
            </div>
          </Card>

          <Card title="执行风控">
            <div className="space-y-1 p-3 text-xs text-zinc-400">
              <p>硬性止损 · 分批止盈 · 部分或全部平仓。</p>
              <p>单笔上限 {settings.notionalCapUsd} USD · 最大 {settings.maxOpenPositions} 仓 · 限频 {settings.rateLimitPerMinute} 次/分钟。</p>
              <p>限频执行 · 专用 API Key · 降低封号 / 封 IP 风险。</p>
            </div>
          </Card>
        </div>
      </main>

      {pendingOrder && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
          <div className="w-80 rounded-lg border border-zinc-700 bg-zinc-900 p-4">
            <h2 className="text-base font-semibold">二次确认</h2>
            <p className="mt-3 text-sm text-zinc-300">{pendingOrder.side === "buy" ? "买入" : "卖出"} {symbol}</p>
            <dl className="mt-3 space-y-1 text-xs text-zinc-400">
              <div className="flex justify-between"><dt>类型</dt><dd>{pendingOrder.type === "limit" ? "限价" : "市价"}</dd></div>
              <div className="flex justify-between"><dt>数量</dt><dd>{pendingOrder.quantity}</dd></div>
              <div className="flex justify-between"><dt>价格</dt><dd>{pendingOrder.type === "limit" ? pendingOrder.price || "—" : "市价"}</dd></div>
              <div className="flex justify-between"><dt>预估</dt><dd>{displayEstimate.toFixed(2)} USDT</dd></div>
            </dl>
            <p className={`mt-3 rounded px-2 py-1 text-xs ${executionMode === "paper" ? "bg-emerald-500/10 text-emerald-300" : "bg-rose-500/10 text-rose-300"}`}>
              {executionMode === "paper" ? "Paper 模式：使用模拟账户，不发送交易所实盘请求。" : "实盘模式：将发送真实交易所请求，请再次确认。"}
            </p>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <button type="button" className="h-8 rounded bg-zinc-800 text-sm" onClick={() => setPendingOrder(null)}>取消</button>
              <button type="button" className={`h-8 rounded text-sm text-white ${pendingOrder.side === "buy" ? "bg-emerald-600" : "bg-rose-600"}`} disabled={executionMode === "paper" ? paperOrder.state === "loading" : order.state === "loading"} onClick={() => void executeOrder(pendingOrder)}>{executionMode === "paper" ? (paperOrder.state === "loading" ? "提交中" : "确认下单") : (order.state === "loading" ? "提交中" : "确认下单")}</button>
            </div>
          </div>
        </div>
      )}

      {showSettings && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
          <div className="max-h-[90vh] w-[720px] overflow-auto rounded-lg border border-zinc-700 bg-zinc-900 p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">前端配置</h2>
              <button type="button" className="rounded bg-zinc-800 px-2 py-1 text-xs" onClick={() => setShowSettings(false)}>关闭</button>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-3 text-xs">
              <label className="col-span-2 text-zinc-400">
                <span className="mb-1 block">主后端 API</span>
                <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.apiBaseUrl} onChange={(event) => setDraftSettings({ ...draftSettings, apiBaseUrl: event.target.value })} />
              </label>
              <label className="col-span-2 text-zinc-400">
                <span className="mb-1 block">Paper 后端 API</span>
                <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.paperApiBaseUrl} onChange={(event) => setDraftSettings({ ...draftSettings, paperApiBaseUrl: event.target.value })} />
              </label>
              <label className="col-span-2 text-zinc-400">
                <span className="mb-1 block">交易对列表（逗号分隔）</span>
                <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={symbolsText} onChange={(event) => setSymbolsText(event.target.value)} />
              </label>
              <label className="col-span-2 text-zinc-400">
                <span className="mb-1 block">K 线周期列表（逗号分隔）</span>
                <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={intervalsText} onChange={(event) => setIntervalsText(event.target.value)} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">默认交易对</span>
                <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.defaultSymbol} onChange={(event) => setDraftSettings({ ...draftSettings, defaultSymbol: event.target.value })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">默认周期</span>
                <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.defaultInterval} onChange={(event) => setDraftSettings({ ...draftSettings, defaultInterval: event.target.value })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">默认数量</span>
                <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.defaultQuantity} onChange={(event) => setDraftSettings({ ...draftSettings, defaultQuantity: event.target.value })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">Paper 资金</span>
                <input type="number" className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.paperBalance} onChange={(event) => setDraftSettings({ ...draftSettings, paperBalance: Number(event.target.value) })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">交易所</span>
                <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.exchange} onChange={(event) => setDraftSettings({ ...draftSettings, exchange: event.target.value })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">K 线数量</span>
                <input type="number" className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.candleLimit} onChange={(event) => setDraftSettings({ ...draftSettings, candleLimit: Number(event.target.value) })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">刷新间隔（ms，0 关闭）</span>
                <input type="number" className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.refreshIntervalMs} onChange={(event) => setDraftSettings({ ...draftSettings, refreshIntervalMs: Number(event.target.value) })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">单笔名义上限（USD）</span>
                <input type="number" className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.notionalCapUsd} onChange={(event) => setDraftSettings({ ...draftSettings, notionalCapUsd: Number(event.target.value) })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">最大同时仓位</span>
                <input type="number" className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.maxOpenPositions} onChange={(event) => setDraftSettings({ ...draftSettings, maxOpenPositions: Number(event.target.value) })} />
              </label>
              <label className="text-zinc-400">
                <span className="mb-1 block">频率限制（次 / 分钟）</span>
                <input type="number" className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={draftSettings.rateLimitPerMinute} onChange={(event) => setDraftSettings({ ...draftSettings, rateLimitPerMinute: Number(event.target.value) })} />
              </label>
              <div className="col-span-2 mt-2 rounded border border-zinc-800 p-3">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-zinc-200">实盘凭据（加密传输）</span>
                  {credentialStatus.state === "ready" && (
                    <span className={credentialStatus.data.configured ? "text-emerald-400" : "text-zinc-400"}>
                      {credentialStatus.data.configured
                        ? credentialStatus.data.persisted
                          ? "已配置 · 已落盘"
                          : "已配置"
                        : "未配置"}
                    </span>
                  )}
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <input className="h-8 rounded border border-zinc-700 bg-zinc-950 px-2" name="binance-api-key" placeholder="API Key" autoComplete="off" spellCheck={false} value={apiKey} onChange={(event) => setApiKey(event.target.value)} />
                  <input className="h-8 rounded border border-zinc-700 bg-zinc-950 px-2" name="binance-api-secret" placeholder="API Secret" type="password" autoComplete="new-password" spellCheck={false} value={apiSecret} onChange={(event) => setApiSecret(event.target.value)} />
                </div>
                {apiKey.length > 0 || apiSecret.length > 0 ? (
                  <p className="mt-1 text-[11px] text-zinc-500">
                    输入长度：Key {apiKey.trim().length} / Secret {apiSecret.trim().length}（最低 32）
                  </p>
                ) : null}
                <button type="button" className="mt-2 h-8 rounded bg-zinc-800 px-3" disabled={apiKey.trim().length < 32 || apiSecret.trim().length < 32} onClick={() => {
                  void (async () => {
                    try {
                      const status = await saveEncryptedCredentials(settings.apiBaseUrl, apiKey, apiSecret);
                      setCredentialStatus({ state: "ready", data: status });
                      setApiKey("");
                      setApiSecret("");
                      appendLog("info", status.persisted ? "实盘凭据已加密落盘" : "实盘凭据已加密保存");
                    } catch (error) {
                      appendLog("error", `凭据保存失败：${errorMessage(error)}`);
                      setCredentialStatus({ state: "error", message: errorMessage(error) });
                    }
                  })();
                }}>加密保存</button>
              </div>
              <div className="col-span-2 mt-2 rounded border border-zinc-800 p-3">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-zinc-200">LLM Provider（密钥加密传输）</span>
                  {llmStatus.state === "ready" && (
                    <span className={llmStatus.data.configured ? "text-emerald-400" : "text-zinc-400"}>
                      {llmStatus.data.configured
                        ? `${llmStatus.data.enabled ? "已启用" : "已配置"}${llmStatus.data.persisted ? " · 已落盘" : ""}`
                        : "未配置"}
                    </span>
                  )}
                </div>
                {llmStatus.state === "ready" && llmStatus.data.configured && (
                  <p className="mt-1 text-xs text-zinc-500">
                    {llmStatus.data.provider} · {llmStatus.data.model} · {llmStatus.data.api_base_url} · {llmStatus.data.enabled ? "已启用" : "未启用"}
                  </p>
                )}
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <label className="text-zinc-400">
                    <span className="mb-1 block">Provider</span>
                    <select className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={llmProvider} onChange={(event) => {
                      const selected = llmProviders.find((item) => item.id === event.target.value);
                      if (!selected) return;
                      setLLMProvider(selected.id);
                      setLLMModel(selected.default_model);
                      setLLMApiBaseUrl(selected.default_api_base_url);
                    }}>
                      {llmProviders.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
                    </select>
                  </label>
                  <label className="text-zinc-400">
                    <span className="mb-1 block">模型</span>
                    <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={llmModel} onChange={(event) => setLLMModel(event.target.value)} />
                  </label>
                  <label className="col-span-2 text-zinc-400">
                    <span className="mb-1 block">API 地址</span>
                    <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" value={llmApiBaseUrl} onChange={(event) => setLLMApiBaseUrl(event.target.value)} />
                  </label>
                  <label className="col-span-2 text-zinc-400">
                    <span className="mb-1 block">API Key（保存后清空且不再返回）</span>
                    <input className="h-8 w-full rounded border border-zinc-700 bg-zinc-950 px-2" type="password" value={llmApiKey} onChange={(event) => setLLMApiKey(event.target.value)} />
                  </label>
                </div>
                <div className="mt-2 flex items-center justify-between">
                  <label className="flex items-center gap-2 text-zinc-300">
                    <input type="checkbox" checked={llmEnabled} onChange={(event) => setLLMEnabled(event.target.checked)} />
                    启用 LLM 决策链
                  </label>
                  <div className="flex gap-2">
                    <button type="button" className="h-8 rounded bg-zinc-800 px-3 disabled:opacity-40" disabled={llmStatus.state !== "ready" || !llmStatus.data.configured} onClick={() => {
                      void (async () => {
                        try {
                          await clearLLMConfig(settings.apiBaseUrl);
                          setLLMStatus({ state: "ready", data: await fetchLLMConfig(settings.apiBaseUrl) });
                          appendLog("info", "LLM 配置已清除");
                        } catch (error) {
                          appendLog("error", `LLM 配置清除失败：${errorMessage(error)}`);
                        }
                      })();
                    }}>清除</button>
                    <button type="button" className="h-8 rounded bg-zinc-800 px-3 disabled:opacity-40" disabled={!llmModel || !llmApiBaseUrl || (!llmApiKey && llmStatus.state !== "ready")} onClick={() => {
                      void (async () => {
                        try {
                          const status = await saveLLMConfig(settings.apiBaseUrl, {
                            provider: llmProvider,
                            model: llmModel,
                            api_base_url: llmApiBaseUrl,
                            enabled: llmEnabled,
                            api_key: llmApiKey || undefined,
                          });
                          setLLMStatus({ state: "ready", data: status });
                          setLLMApiKey("");
                          appendLog("info", "LLM 配置已加密保存");
                        } catch (error) {
                          appendLog("error", `LLM 配置保存失败：${errorMessage(error)}`);
                        }
                      })();
                    }}>加密保存</button>
                  </div>
                </div>
              </div>
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" className="h-8 rounded bg-zinc-800 px-3 text-xs" onClick={() => {
                setDraftSettings(DEFAULT_SETTINGS);
                setSymbolsText(DEFAULT_SETTINGS.symbols.join(", "));
                setIntervalsText(DEFAULT_SETTINGS.intervals.join(", "));
              }}>恢复默认</button>
              <button type="button" className="h-8 rounded bg-sky-600 px-3 text-xs font-medium text-white" onClick={() => {
                const symbols = parseList(symbolsText);
                const intervals = parseList(intervalsText);
                const next = {
                  ...draftSettings,
                  symbols: symbols.length ? symbols : DEFAULT_SETTINGS.symbols,
                  intervals: intervals.length ? intervals : DEFAULT_SETTINGS.intervals,
                  apiBaseUrl: normalizeBaseUrl(draftSettings.apiBaseUrl) || DEFAULT_SETTINGS.apiBaseUrl,
                  paperApiBaseUrl: normalizeBaseUrl(draftSettings.paperApiBaseUrl) || DEFAULT_SETTINGS.paperApiBaseUrl,
                };
                setSettings(next);
                setSymbolsText(next.symbols.join(", "));
                setIntervalsText(next.intervals.join(", "));
                setShowSettings(false);
                appendLog("info", `配置已保存：主后端 ${next.apiBaseUrl} · Paper ${next.paperApiBaseUrl}`);
              }}>保存并连接</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
