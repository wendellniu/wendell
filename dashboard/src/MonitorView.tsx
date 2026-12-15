import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import {
  fetchHealth,
  fetchOrders,
  fetchPaperAccountSummary,
  fetchPaperPositions,
  fetchPaperRiskEvents,
  fetchRiskEvents,
  fetchSignals,
  fetchStrategies,
  type Health,
  type OrderState,
  type PaperAccountSummary,
  type PaperPosition,
  type PaperRiskEvent,
  type RiskEvent,
  type Signal,
  type StrategyState,
} from "./api";
import {
  controlStrategy,
  emergencyStop,
  fetchEquityHistory,
  type EquityPoint,
} from "./monitorApi";
import {
  mockAccount,
  mockEquityHistory,
  mockHealth,
  mockOrders,
  mockPaperRisks,
  mockPositions,
  mockRiskEvents,
  mockSignals,
  mockStrategies,
} from "./mock";
import type { DashboardSettings } from "./settings";

type LoadState<T> =
  | { state: "loading" }
  | { state: "empty"; message?: string }
  | { state: "error"; message: string }
  | { state: "ready"; data: T };

type LogEntry = { time: string; level: "info" | "warn" | "error"; message: string };

type Confirmation =
  | { kind: "strategy"; strategy: StrategyState; action: "start" | "stop" }
  | { kind: "emergency" };

type Props = {
  settings: DashboardSettings;
  onToggleMock: (next: boolean) => void;
};

function errorMessage(error: unknown, fallback = "请求失败") {
  return error instanceof Error ? error.message : fallback;
}

function formatDate(value: string) {
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function fmt(value: string | number | null | undefined, digits = 2) {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? parsed.toLocaleString("zh-CN", { minimumFractionDigits: 0, maximumFractionDigits: digits })
    : String(value);
}

function isPositive(value: string | number | null | undefined) {
  return Number(value) >= 0;
}

function Card({ title, aside, children, className = "" }: { title: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`flex min-h-0 flex-col rounded-lg border border-zinc-800 bg-zinc-900/80 ${className}`}>
      <header className="flex h-10 shrink-0 items-center justify-between border-b border-zinc-800 px-3 text-sm font-medium text-zinc-300">
        <span>{title}</span>
        {aside}
      </header>
      <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
    </section>
  );
}

function DataTable({ headings, children }: { headings: string[]; children: ReactNode }) {
  return (
    <div className="h-full overflow-auto">
      <table className="w-full text-left text-xs">
        <thead className="sticky top-0 bg-zinc-900 text-zinc-500">
          <tr className="h-8">
            {headings.map((heading) => <th key={heading} className="whitespace-nowrap px-3 font-medium">{heading}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-800/70 text-zinc-200">{children}</tbody>
      </table>
    </div>
  );
}

function LoadBlock({ state, empty = "暂无数据" }: { state: "loading" | "empty"; empty?: string }) {
  return (
    <div className="flex h-full min-h-20 items-center justify-center text-xs text-zinc-500">
      {state === "loading" ? "加载中..." : empty}
    </div>
  );
}

function Kpi({ label, value, tone = "normal", hint }: { label: string; value: string; tone?: "normal" | "up" | "down"; hint?: string }) {
  const color = tone === "up" ? "text-rose-400" : tone === "down" ? "text-emerald-400" : "text-zinc-100";
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/80 px-4 py-3">
      <p className="text-xs text-zinc-500">{label}</p>
      <p className={`mt-1 text-xl font-semibold tabular-nums ${color}`}>{value}</p>
      {hint && <p className="mt-1 text-[11px] text-zinc-600">{hint}</p>}
    </div>
  );
}

export default function MonitorView({ settings, onToggleMock }: Props) {
  const [health, setHealth] = useState<LoadState<Health>>({ state: "loading" });
  const [account, setAccount] = useState<LoadState<PaperAccountSummary>>({ state: "loading" });
  const [positions, setPositions] = useState<LoadState<PaperPosition[]>>({ state: "loading" });
  const [strategies, setStrategies] = useState<LoadState<StrategyState[]>>({ state: "loading" });
  const [signals, setSignals] = useState<LoadState<Signal[]>>({ state: "loading" });
  const [risks, setRisks] = useState<LoadState<RiskEvent[]>>({ state: "loading" });
  const [orders, setOrders] = useState<LoadState<OrderState[]>>({ state: "loading" });
  const [paperRisks, setPaperRisks] = useState<LoadState<PaperRiskEvent[]>>({ state: "loading" });
  const [equity, setEquity] = useState<LoadState<EquityPoint[]>>({ state: "loading" });
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [actionBusy, setActionBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [monitorTab, setMonitorTab] = useState<"positions" | "orders" | "decisions">("positions");

  const chartContainerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const equitySeriesRef = useRef<ISeriesApi<"Area"> | null>(null);
  const realizedSeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const [chartReady, setChartReady] = useState(false);

  const appendLog = useCallback((level: LogEntry["level"], message: string) => {
    setLogs((current) => [{ time: new Date().toISOString(), level, message }, ...current].slice(0, 80));
  }, []);

  const load = useCallback(async () => {
    setNotice(null);
    if (settings.mockMode) {
      setHealth({ state: "ready", data: mockHealth() });
      setAccount({ state: "ready", data: mockAccount() });
      setPositions({ state: "ready", data: mockPositions() });
      setStrategies({ state: "ready", data: mockStrategies() });
      setSignals({ state: "ready", data: mockSignals() });
      setRisks({ state: "ready", data: mockRiskEvents() });
      setOrders({ state: "ready", data: mockOrders() });
      setPaperRisks({ state: "ready", data: mockPaperRisks() });
      setEquity({ state: "ready", data: mockEquityHistory() });
      setUpdatedAt(new Date().toISOString());
      return;
    }

    setHealth({ state: "loading" });
    setAccount({ state: "loading" });
    setPositions({ state: "loading" });
    setStrategies({ state: "loading" });
    setSignals({ state: "loading" });
    setRisks({ state: "loading" });
    setOrders({ state: "loading" });
    setPaperRisks({ state: "loading" });
    setEquity({ state: "loading" });

    const settle = async <T,>(
      setter: (value: LoadState<T>) => void,
      loader: () => Promise<T>,
      label: string,
      treat404AsEmpty = false,
    ) => {
      try {
        const data = await loader();
        setter(Array.isArray(data) && data.length === 0 ? { state: "empty" } : { state: "ready", data });
      } catch (error) {
        const status = (error as { status?: number }).status;
        if (treat404AsEmpty && status === 404) {
          setter({ state: "empty", message: "当前后端未提供该接口" });
        } else {
          setter({ state: "error", message: errorMessage(error) });
          appendLog("error", `${label}加载失败：${errorMessage(error)}`);
        }
      }
    };

    const base = settings.apiBaseUrl;
    const paper = settings.paperApiBaseUrl;
    await Promise.all([
      settle(setHealth, () => fetchHealth(base), "健康检查"),
      settle(setAccount, () => fetchPaperAccountSummary(paper), "账户权益"),
      settle(setPositions, () => fetchPaperPositions(paper), "实时持仓"),
      settle(setStrategies, () => fetchStrategies(base), "策略状态"),
      settle(setSignals, () => fetchSignals(base), "交易信号"),
      settle(setRisks, () => fetchRiskEvents(base), "风控告警", true),
      settle(setOrders, () => fetchOrders(base, settings.exchange), "订单记录"),
      settle(setPaperRisks, () => fetchPaperRiskEvents(paper), "自动决策"),
      settle(setEquity, () => fetchEquityHistory(paper), "盈亏曲线", true),
    ]);
    setUpdatedAt(new Date().toISOString());
  }, [appendLog, settings]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (settings.refreshIntervalMs <= 0) return;
    const timer = window.setInterval(() => void load(), settings.refreshIntervalMs);
    return () => window.clearInterval(timer);
  }, [load, settings.refreshIntervalMs]);

  useEffect(() => {
    const el = chartContainerRef.current;
    if (!el || chartRef.current) return;
    const chart = createChart(el, {
      layout: { background: { color: "transparent" }, textColor: "#a1a1aa" },
      grid: { vertLines: { color: "#27272a" }, horzLines: { color: "#27272a" } },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: "#3f3f46" },
      timeScale: { borderColor: "#3f3f46", timeVisible: true },
    });
    equitySeriesRef.current = chart.addAreaSeries({
      lineColor: "#38bdf8",
      topColor: "#38bdf844",
      bottomColor: "#38bdf804",
      lineWidth: 2,
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    realizedSeriesRef.current = chart.addLineSeries({
      color: "#34d399",
      lineWidth: 1,
      priceLineVisible: false,
    });
    chartRef.current = chart;
    const observer = new ResizeObserver(() => {
      chart.applyOptions({
        width: chartContainerRef.current?.clientWidth,
        height: chartContainerRef.current?.clientHeight,
      });
    });
    observer.observe(el);
    setChartReady(true);
    return () => {
      observer.disconnect();
      chart.remove();
      chartRef.current = null;
      equitySeriesRef.current = null;
      realizedSeriesRef.current = null;
      setChartReady(false);
    };
  }, []);

  useEffect(() => {
    if (!chartReady || equity.state !== "ready") return;
    const sorted = [...equity.data].sort((a, b) => new Date(a.time).getTime() - new Date(b.time).getTime());
    equitySeriesRef.current?.setData(
      sorted.map((point) => ({
        time: Math.floor(new Date(point.time).getTime() / 1000) as UTCTimestamp,
        value: point.equity,
      })),
    );
    const initial = Number(account.state === "ready" ? account.data.initial_balance : 10000);
    realizedSeriesRef.current?.setData(
      sorted.map((point) => ({
        time: Math.floor(new Date(point.time).getTime() / 1000) as UTCTimestamp,
        value: initial + point.realized,
      })),
    );
    chartRef.current?.timeScale().fitContent();
  }, [chartReady, equity, account]);

  const applyStrategyAction = useCallback(async (strategy: StrategyState, action: "start" | "stop") => {
    setActionBusy(true);
    setNotice(null);
    try {
      if (settings.mockMode) {
        setStrategies((current) =>
          current.state === "ready"
            ? { state: "ready", data: current.data.map((item) => item.id === strategy.id ? { ...item, status: action === "start" ? "running" : "stopped" } : item) }
            : current,
        );
        appendLog("info", `策略「${strategy.name}」已${action === "start" ? "启动" : "停止"}（模拟）`);
        setNotice({ tone: "ok", text: `策略「${strategy.name}」已${action === "start" ? "启动" : "停止"}` });
      } else {
        const result = await controlStrategy(settings.apiBaseUrl, strategy.id, action);
        setStrategies((current) =>
          current.state === "ready"
            ? { state: "ready", data: current.data.map((item) => item.id === strategy.id ? { ...item, status: result.status } : item) }
            : current,
        );
        appendLog("info", `策略「${strategy.name}」已${action === "start" ? "启动" : "停止"}`);
        setNotice({ tone: "ok", text: `策略「${strategy.name}」状态已更新为 ${result.status}` });
      }
    } catch (error) {
      appendLog("error", `策略${action === "start" ? "启动" : "停止"}失败：${errorMessage(error)}`);
      setNotice({ tone: "error", text: errorMessage(error) });
    } finally {
      setActionBusy(false);
      setConfirmation(null);
    }
  }, [appendLog, settings]);

  const applyEmergencyStop = useCallback(async () => {
    setActionBusy(true);
    setNotice(null);
    try {
      if (settings.mockMode) {
        const openCount = positions.state === "ready" ? positions.data.filter((item) => item.status === "open").length : 0;
        setPositions((current) =>
          current.state === "ready"
            ? { state: "ready", data: current.data.map((item) => item.status === "open" ? { ...item, status: "closed" } : item) }
            : current,
        );
        setStrategies((current) =>
          current.state === "ready"
            ? { state: "ready", data: current.data.map((item) => ({ ...item, status: "stopped" })) }
            : current,
        );
        setAccount((current) =>
          current.state === "ready"
            ? { state: "ready", data: { ...current.data, open_positions: 0, used_margin: "0" } }
            : current,
        );
        appendLog("warn", `风控紧急关闭：已平掉 ${openCount} 个仓位并停止全部策略（模拟）`);
        setNotice({ tone: "ok", text: `紧急关闭完成，已平掉 ${openCount} 个仓位并停止全部策略` });
      } else {
        const result = await emergencyStop(settings.paperApiBaseUrl);
        appendLog("warn", `风控紧急关闭：${result.message}`);
        setNotice({ tone: "ok", text: `紧急关闭完成：${result.message}` });
        await load();
      }
    } catch (error) {
      appendLog("error", `紧急关闭失败：${errorMessage(error)}`);
      setNotice({ tone: "error", text: errorMessage(error) });
    } finally {
      setActionBusy(false);
      setConfirmation(null);
    }
  }, [appendLog, load, positions, settings]);

  const summary = useMemo(() => {
    if (account.state !== "ready") return null;
    const data = account.data;
    return {
      balance: fmt(data.balance),
      margin: fmt(data.used_margin),
      unrealized: fmt(data.unrealized_pnl),
      realized: fmt(data.realized_pnl),
      returnRate: `${(Number(data.total_return_rate) * 100).toFixed(2)}%`,
      open: fmt(data.open_positions, 0),
    };
  }, [account]);

  const openPositions = positions.state === "ready" ? positions.data.filter((item) => item.status === "open") : [];
  const healthText = health.state === "ready" ? `${health.data.status} · ${health.data.environment}` : health.state === "error" ? "离线" : "检测中";
  const connected = health.state === "ready";
  const alertCount = [health, account, positions, strategies, signals, risks, orders, paperRisks, equity].filter((item) => item.state === "error").length;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-auto p-2">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-900/80 px-3 py-2">
        <div className="flex items-center gap-3 text-xs">
          <span className="text-sm font-semibold tracking-wide">监控概览</span>
          <span className={`flex items-center gap-1.5 rounded-md px-2 py-1 ${connected ? "bg-emerald-500/10 text-emerald-300" : "bg-rose-500/10 text-rose-300"}`}>
            <span className={`h-2 w-2 rounded-full ${connected ? "bg-emerald-400" : "bg-rose-400"}`} />
            {healthText}
          </span>
          <button type="button" onClick={() => onToggleMock(!settings.mockMode)} className={`rounded-md px-2 py-1 ${settings.mockMode ? "bg-violet-500/15 text-violet-300" : "bg-zinc-800 text-zinc-300"}`}>
            {settings.mockMode ? "模拟数据 · 点击切真实" : "真实 API · 点击切模拟"}
          </button>
          {updatedAt && <span className="text-zinc-600">更新于 {formatDate(updatedAt)}</span>}
        </div>
        <div className="flex items-center gap-2">
          {notice && (
            <span className={`rounded px-2 py-1 ${notice.tone === "ok" ? "bg-emerald-500/10 text-emerald-300" : "bg-rose-500/10 text-rose-300"}`}>{notice.text}</span>
          )}
          {alertCount > 0 && <span className="rounded bg-amber-500/15 px-2 py-1 text-amber-300">告警 {alertCount}</span>}
          <button type="button" onClick={() => void load()} className="h-8 rounded-md bg-zinc-800 px-3 text-xs">刷新</button>
          <button
            type="button"
            onClick={() => setConfirmation({ kind: "emergency" })}
            className="h-8 rounded-md bg-rose-700 px-3 text-xs font-semibold text-white hover:bg-rose-600"
          >
            风控紧急关闭
          </button>
        </div>
      </div>

      <div className="grid shrink-0 grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label="账户余额 (USDT)" value={summary?.balance ?? "—"} />
        <Kpi label="已用保证金" value={summary?.margin ?? "—"} />
        <Kpi label="未实现盈亏" value={`${isPositive(account.state === "ready" ? account.data.unrealized_pnl : 0) ? "+" : ""}${summary?.unrealized ?? "—"}`} tone={isPositive(account.state === "ready" ? account.data.unrealized_pnl : 0) ? "up" : "down"} />
        <Kpi label="已实现盈亏" value={`${isPositive(account.state === "ready" ? account.data.realized_pnl : 0) ? "+" : ""}${summary?.realized ?? "—"}`} tone={isPositive(account.state === "ready" ? account.data.realized_pnl : 0) ? "up" : "down"} />
        <Kpi label="累计收益率" value={summary?.returnRate ?? "—"} tone={isPositive(account.state === "ready" ? account.data.total_return_rate : 0) ? "up" : "down"} />
        <Kpi label="开放仓位" value={summary?.open ?? "—"} />
      </div>

      <Card title="账户权益 / 盈亏曲线" className="min-h-[240px] flex-1" aside={<span className="flex items-center gap-3 text-[11px] text-zinc-500"><span className="text-sky-400">■ 账户权益</span><span className="text-emerald-400">■ 已实现盈亏基准</span></span>}>
        <div className="relative h-full min-h-[200px]">
          <div ref={chartContainerRef} className="absolute inset-0" />
          {equity.state !== "ready" && (
            <div className="absolute inset-0 flex items-center justify-center bg-zinc-950/40 text-xs text-zinc-400">
              {equity.state === "loading" ? "加载中..." : equity.state === "error" ? equity.message : "暂无曲线数据"}
            </div>
          )}
        </div>
      </Card>

      <div className="grid min-h-[300px] flex-1 grid-cols-1 gap-2 lg:grid-cols-2">
        <div className="grid min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-2">
          <Card
            title="实时持仓 / 订单 / 决策"
            className="min-h-0"
            aside={
              <div className="flex gap-1">
                {([["positions", "持仓"], ["orders", "订单"], ["decisions", "决策"]] as const).map(([key, label]) => (
                  <button key={key} type="button" onClick={() => setMonitorTab(key)} className={`rounded px-2 py-0.5 text-xs ${monitorTab === key ? "bg-zinc-700 text-white" : "text-zinc-500"}`}>{label}</button>
                ))}
              </div>
            }
          >
            {monitorTab === "positions" && (positions.state === "ready" ? (
              openPositions.length > 0 ? (
                <DataTable headings={["交易对", "方向", "名义(USDT)", "杠杆", "开仓价", "现价", "保证金"]}>
                  {openPositions.map((item) => (
                    <tr key={item.position_id}>
                      <td className="px-3 py-2 font-medium">{item.symbol}</td>
                      <td className={`px-3 py-2 ${item.side === "long" ? "text-rose-400" : "text-emerald-400"}`}>{item.side === "long" ? "多" : "空"}</td>
                      <td className="px-3 py-2">{fmt(item.notional)}</td>
                      <td className="px-3 py-2">{fmt(item.leverage, 0)}x</td>
                      <td className="px-3 py-2">{fmt(item.entry_price)}</td>
                      <td className="px-3 py-2">{fmt(item.last_price)}</td>
                      <td className="px-3 py-2">{fmt(item.margin_used)}</td>
                    </tr>
                  ))}
                </DataTable>
              ) : <LoadBlock state="empty" empty="当前没有开放仓位" />
            ) : positions.state === "error" ? <p className="p-3 text-xs text-rose-300">{positions.message}</p> : <LoadBlock state={positions.state} empty={positions.state === "empty" ? positions.message : undefined} />)}

            {monitorTab === "orders" && (orders.state === "ready" ? orders.data.length > 0 ? (
              <DataTable headings={["订单 ID", "状态", "成交量", "均价", "原因"]}>
                {orders.data.map((item) => (
                  <tr key={item.order_id}>
                    <td className="px-3 py-2">{item.order_id}</td>
                    <td className="px-3 py-2">{item.status}</td>
                    <td className="px-3 py-2">{fmt(item.filled_quantity, 4)}</td>
                    <td className="px-3 py-2">{fmt(item.average_fill_price)}</td>
                    <td className="px-3 py-2 text-zinc-500">{item.reason ?? "—"}</td>
                  </tr>
                ))}
              </DataTable>
            ) : <LoadBlock state="empty" empty="暂无订单记录" /> : orders.state === "error" ? <p className="p-3 text-xs text-rose-300">{orders.message}</p> : <LoadBlock state={orders.state} empty={orders.state === "empty" ? orders.message : undefined} />)}

            {monitorTab === "decisions" && (paperRisks.state === "ready" ? paperRisks.data.length > 0 ? (
              <DataTable headings={["时间", "动作", "交易对", "结果", "原因", "延迟"]}>
                {paperRisks.data.map((item) => (
                  <tr key={item.request_id}>
                    <td className="px-3 py-2">{formatDate(item.created_at)}</td>
                    <td className="px-3 py-2">{item.action}</td>
                    <td className="px-3 py-2">{item.symbol}</td>
                    <td className={`px-3 py-2 ${item.accepted ? "text-emerald-400" : "text-rose-400"}`}>{item.accepted ? "通过" : "拒绝"}</td>
                    <td className="px-3 py-2 text-zinc-500">{item.reason ?? "—"}</td>
                    <td className="px-3 py-2">{item.latency_ms.toFixed(2)}ms</td>
                  </tr>
                ))}
              </DataTable>
            ) : <LoadBlock state="empty" empty="暂无自动决策记录" /> : paperRisks.state === "error" ? <p className="p-3 text-xs text-rose-300">{paperRisks.message}</p> : <LoadBlock state={paperRisks.state} empty={paperRisks.state === "empty" ? paperRisks.message : undefined} />)}
          </Card>

          <Card title="策略状态与启停" className="min-h-0" aside={<span className="text-[11px] text-zinc-600">启停操作需二次确认</span>}>
            <div className="h-full overflow-auto p-2">
              {strategies.state === "ready" ? strategies.data.map((item) => {
                const running = item.status === "running";
                return (
                  <div key={item.id} className="mb-2 flex items-center justify-between gap-2 rounded border border-zinc-800 p-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-sm font-medium">{item.name}</span>
                        <span className={`rounded px-1.5 py-0.5 text-[10px] ${running ? "bg-emerald-500/15 text-emerald-300" : "bg-zinc-700 text-zinc-400"}`}>{running ? "运行中" : "已停止"}</span>
                      </div>
                      <p className="mt-0.5 text-xs text-zinc-500">{item.symbol} · {Object.entries(item.parameters ?? {}).map(([key, value]) => `${key}=${value}`).join(" · ")}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => setConfirmation({ kind: "strategy", strategy: item, action: running ? "stop" : "start" })}
                      className={`shrink-0 rounded px-3 py-1 text-xs ${running ? "bg-rose-600/90 text-white" : "bg-emerald-600/90 text-white"}`}
                    >
                      {running ? "停止" : "启动"}
                    </button>
                  </div>
                );
              }) : strategies.state === "error" ? <p className="p-3 text-xs text-rose-300">{strategies.message}</p> : <LoadBlock state={strategies.state} empty={strategies.state === "empty" ? strategies.message : undefined} />}
            </div>
          </Card>
        </div>

        <div className="grid min-h-0 grid-rows-2 gap-2">
          <Card title="风控告警" className="min-h-0">
            {risks.state === "ready" ? risks.data.length > 0 ? (
              <DataTable headings={["时间", "级别", "规则", "信息"]}>
                {risks.data.map((item) => (
                  <tr key={item.id}>
                    <td className="px-3 py-2">{formatDate(item.created_at)}</td>
                    <td className={`px-3 py-2 ${item.level === "critical" ? "text-rose-400" : item.level === "warning" ? "text-amber-300" : "text-zinc-400"}`}>{item.level}</td>
                    <td className="px-3 py-2">{item.rule}</td>
                    <td className="px-3 py-2 text-zinc-400">{item.message}</td>
                  </tr>
                ))}
              </DataTable>
            ) : <LoadBlock state="empty" empty="暂无风控告警" /> : risks.state === "error" ? <p className="p-3 text-xs text-rose-300">{risks.message}</p> : <LoadBlock state={risks.state} empty={risks.state === "empty" ? risks.message : undefined} />}
          </Card>

          <Card title="最新交易信号" className="min-h-0">
            {signals.state === "ready" ? signals.data.length > 0 ? (
              <DataTable headings={["时间", "策略", "交易对", "动作", "理由"]}>
                {signals.data.map((item, index) => (
                  <tr key={`${item.created_at}-${index}`}>
                    <td className="px-3 py-2">{formatDate(item.created_at)}</td>
                    <td className="px-3 py-2">{item.strategy_id}</td>
                    <td className="px-3 py-2">{item.symbol}</td>
                    <td className={`px-3 py-2 ${item.action === "buy" ? "text-rose-400" : item.action === "sell" ? "text-emerald-400" : "text-zinc-400"}`}>{item.action}</td>
                    <td className="px-3 py-2 text-zinc-500">{item.reason}</td>
                  </tr>
                ))}
              </DataTable>
            ) : <LoadBlock state="empty" empty="暂无交易信号" /> : signals.state === "error" ? <p className="p-3 text-xs text-rose-300">{signals.message}</p> : <LoadBlock state={signals.state} empty={signals.state === "empty" ? signals.message : undefined} />}
          </Card>
        </div>
      </div>

      <Card title="操作日志" className="h-28 shrink-0">
        <div className="h-full overflow-auto p-2 font-mono text-[11px]">
          {logs.length === 0 ? <p className="py-4 text-center text-zinc-600">暂无操作日志</p> : logs.map((entry, index) => (
            <p key={`${entry.time}-${index}`} className={entry.level === "error" ? "text-rose-300" : entry.level === "warn" ? "text-amber-300" : "text-zinc-500"}>
              {formatDate(entry.time)} · {entry.message}
            </p>
          ))}
        </div>
      </Card>

      {confirmation && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
          <div className="w-[420px] rounded-lg border border-zinc-700 bg-zinc-900 p-5">
            <h2 className="text-base font-semibold">
              {confirmation.kind === "emergency" ? "风控紧急关闭 — 二次确认" : `确认${confirmation.action === "start" ? "启动" : "停止"}策略`}
            </h2>
            {confirmation.kind === "strategy" ? (
              <div className="mt-3 text-sm text-zinc-300">
                <p>即将{confirmation.action === "start" ? "启动" : "停止"}策略：</p>
                <div className="mt-2 rounded border border-zinc-800 bg-zinc-950 p-3 text-xs">
                  <p className="font-medium">{confirmation.strategy.name}</p>
                  <p className="mt-1 text-zinc-500">{confirmation.strategy.symbol} · ID: {confirmation.strategy.id}</p>
                </div>
                <p className="mt-3 text-xs text-zinc-500">启动后策略将按配置自动产生信号；停止后不再产生新信号。</p>
              </div>
            ) : (
              <div className="mt-3 text-sm text-zinc-300">
                <p className="text-rose-300">此操作会平掉当前全部开放仓位，并停止所有运行中的策略。</p>
                <div className="mt-2 rounded border border-rose-900/60 bg-rose-950/30 p-3 text-xs text-zinc-300">
                  <p>开放仓位：{openPositions.length} 个</p>
                  <p className="mt-1">运行中策略：{strategies.state === "ready" ? strategies.data.filter((item) => item.status === "running").length : "—"} 个</p>
                </div>
                <p className="mt-3 text-xs text-zinc-500">该操作不可撤销，请确认后再继续。</p>
              </div>
            )}
            <div className="mt-5 grid grid-cols-2 gap-2">
              <button type="button" disabled={actionBusy} onClick={() => setConfirmation(null)} className="h-9 rounded bg-zinc-800 text-sm">取消</button>
              <button
                type="button"
                disabled={actionBusy}
                onClick={() => void (confirmation.kind === "emergency" ? applyEmergencyStop() : applyStrategyAction(confirmation.strategy, confirmation.action))}
                className={`h-9 rounded text-sm font-semibold text-white ${confirmation.kind === "emergency" ? "bg-rose-600" : confirmation.action === "start" ? "bg-emerald-600" : "bg-amber-600"} disabled:opacity-60`}
              >
                {actionBusy ? "处理中..." : confirmation.kind === "emergency" ? "确认紧急关闭" : "确认"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
