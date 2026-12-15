import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  cancelOrder,
  fetchCandles,
  fetchHealth,
  queryOrder,
  submitOrder,
  type Candle,
  type Health,
  type OrderAction,
  type OrderState,
  fetchPaperSnapshot,
  type PaperSnapshot,
} from "./api";

type LoadState<T> =
  | { state: "loading" }
  | { state: "empty" }
  | { state: "error"; message: string }
  | { state: "ready"; data: T };

const API_BASE_URL_KEY = "quant-dashboard-api-base-url";
const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

function format(value: string | null) {
  return value ?? "—";
}

function StateMessage({
  state,
  empty,
}: {
  state: "loading" | "empty";
  empty?: string;
}) {
  return (
    <p className="text-sm text-slate-500">
      {state === "loading" ? "加载中..." : empty ?? "暂无数据"}
    </p>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="mb-4 text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export default function App() {
  const [apiBaseUrl, setApiBaseUrl] = useState(
    () => localStorage.getItem(API_BASE_URL_KEY) ?? DEFAULT_API_BASE_URL,
  );
  const [savedBaseUrl, setSavedBaseUrl] = useState(apiBaseUrl);
  const [health, setHealth] = useState<LoadState<Health>>({ state: "loading" });
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [interval, setInterval] = useState("1m");
  const [candles, setCandles] = useState<LoadState<Candle[]>>({ state: "loading" });
  const [orderAction, setOrderAction] = useState<OrderAction>("submit");
  const [orderId, setOrderId] = useState("");
  const [orderQuantity, setOrderQuantity] = useState("0.001");
  const [orderPrice, setOrderPrice] = useState("");
  const [order, setOrder] = useState<LoadState<OrderState>>({ state: "empty" });
  const [paper, setPaper] = useState<LoadState<PaperSnapshot>>({ state: "loading" });

  useEffect(() => {
    localStorage.setItem(API_BASE_URL_KEY, apiBaseUrl);
  }, [apiBaseUrl]);

  const loadHealth = useCallback(async (baseUrl: string) => {
    setHealth({ state: "loading" });
    try {
      setHealth({ state: "ready", data: await fetchHealth(baseUrl) });
    } catch (error) {
      setHealth({
        state: "error",
        message: error instanceof Error ? error.message : "请求失败",
      });
    }
  }, []);

  const loadCandles = useCallback(
    async (baseUrl: string, candleSymbol: string, candleInterval: string) => {
      setCandles({ state: "loading" });
      try {
        const data = await fetchCandles(baseUrl, candleSymbol, candleInterval);
        setCandles(data.length ? { state: "ready", data } : { state: "empty" });
      } catch (error) {
        setCandles({
          state: "error",
          message: error instanceof Error ? error.message : "请求失败",
        });
      }
    },
    [],
  );

  const runOrder = useCallback(
    async (action: OrderAction) => {
      setOrder({ state: "loading" });
      try {
        const data =
          action === "submit"
            ? await submitOrder(savedBaseUrl, {
                exchange: "binance",
                symbol,
                side: "buy",
                order_type: orderPrice ? "limit" : "market",
                quantity: orderQuantity,
                price: orderPrice ? orderPrice : undefined,
              })
            : action === "cancel"
              ? await cancelOrder(savedBaseUrl, orderId)
              : await queryOrder(savedBaseUrl, orderId);
        setOrder({ state: "ready", data });
      } catch (error) {
        setOrder({
          state: "error",
          message: error instanceof Error ? error.message : "请求失败",
        });
      }
    },
    [savedBaseUrl, symbol, orderQuantity, orderPrice, orderId],
  );

  useEffect(() => {
    void loadHealth(savedBaseUrl);
  }, [savedBaseUrl, loadHealth]);

  const loadPaper = useCallback(async (baseUrl: string) => {
    setPaper({ state: "loading" });
    try {
      setPaper({ state: "ready", data: await fetchPaperSnapshot(baseUrl) });
    } catch (error) {
      setPaper({ state: "error", message: error instanceof Error ? error.message : "请求失败" });
    }
  }, []);

  useEffect(() => {
    void loadCandles(savedBaseUrl, symbol, interval);
  }, [savedBaseUrl, symbol, interval, loadCandles]);

  useEffect(() => {
    void loadPaper(savedBaseUrl);
  }, [savedBaseUrl, loadPaper]);

  return (
    <main className="min-h-screen bg-slate-50 p-6">
      <div className="mx-auto flex max-w-6xl flex-col gap-6">
        <header className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h1 className="text-2xl font-semibold">量化交易平台 Dashboard</h1>
          <p className="mt-1 text-sm text-slate-500">健康检查 / K 线 / 订单操作</p>
          <form
            className="mt-4 flex flex-wrap items-end gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              setSavedBaseUrl(apiBaseUrl.trim().replace(/\/$/, ""));
            }}
          >
            <label className="min-w-72 flex-1 text-sm">
              <span className="mb-1 block">API Base URL</span>
              <input
                className="w-full rounded-md border border-slate-300 px-3 py-2"
                value={apiBaseUrl}
                onChange={(event) => setApiBaseUrl(event.target.value)}
              />
            </label>
            <button type="submit" className="rounded-md bg-slate-900 px-4 py-2 text-sm text-white">
              连接
            </button>
          </form>
        </header>

        <div className="grid gap-6 lg:grid-cols-2">
          <Panel title="健康状态">
            {health.state === "ready" ? (
              <div className="flex items-center gap-3">
                <span className={`h-3 w-3 rounded-full ${health.data.status === "ok" ? "bg-emerald-500" : "bg-amber-500"}`} />
                <span className="font-medium">{health.data.status}</span>
                <span className="text-sm text-slate-500">{health.data.environment}</span>
              </div>
            ) : health.state === "error" ? (
              <p className="text-sm text-rose-600">{health.message}</p>
            ) : (
              <StateMessage state={health.state} />
            )}
          </Panel>

          <Panel title="K 线数据">
            <form className="mb-4 grid gap-3 sm:grid-cols-3" onSubmit={(event) => event.preventDefault()}>
              <label className="text-sm">
                <span className="mb-1 block">交易对</span>
                <input className="w-full rounded-md border border-slate-300 px-3 py-2" value={symbol} onChange={(event) => setSymbol(event.target.value.toUpperCase())} />
              </label>
              <label className="text-sm">
                <span className="mb-1 block">周期</span>
                <select className="w-full rounded-md border border-slate-300 px-3 py-2" value={interval} onChange={(event) => setInterval(event.target.value)}>
                  <option value="1m">1m</option>
                  <option value="5m">5m</option>
                  <option value="15m">15m</option>
                  <option value="1h">1h</option>
                  <option value="4h">4h</option>
                  <option value="1d">1d</option>
                </select>
              </label>
              <button type="button" className="self-end rounded-md bg-slate-900 px-4 py-2 text-sm text-white" onClick={() => void loadCandles(savedBaseUrl, symbol, interval)}>
                刷新
              </button>
            </form>
            {candles.state === "ready" ? (
              <div className="max-h-80 overflow-auto">
                <table className="w-full text-left text-sm">
                  <thead><tr className="text-slate-500"><th>时间</th><th>开</th><th>高</th><th>低</th><th>收</th></tr></thead>
                  <tbody>
                    {candles.data.map((candle) => (
                      <tr key={candle.open_time} className="border-t border-slate-100">
                        <td>{new Date(candle.open_time).toLocaleString()}</td>
                        <td>{candle.open}</td>
                        <td>{candle.high}</td>
                        <td>{candle.low}</td>
                        <td>{candle.close}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : candles.state === "error" ? (
              <p className="text-sm text-rose-600">{candles.message}</p>
            ) : (
              <StateMessage state={candles.state} />
            )}
          </Panel>

          <Panel title="Paper 合约账户">
            <button type="button" className="mb-4 rounded-md border border-slate-300 px-3 py-1.5 text-sm" onClick={() => void loadPaper(savedBaseUrl)}>
              刷新
            </button>
            {paper.state === "ready" ? (
              <div className="space-y-4 text-sm">
                <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  <div><dt className="text-slate-500">余额</dt><dd>${paper.data.summary.balance}</dd></div>
                  <div><dt className="text-slate-500">已用保证金</dt><dd>${paper.data.summary.used_margin}</dd></div>
                  <div><dt className="text-slate-500">未实现盈亏</dt><dd>${paper.data.summary.unrealized_pnl}</dd></div>
                  <div><dt className="text-slate-500">已实现盈亏</dt><dd>${paper.data.summary.realized_pnl}</dd></div>
                  <div><dt className="text-slate-500">累计收益率</dt><dd>{(Number(paper.data.summary.total_return_rate) * 100).toFixed(2)}%</dd></div>
                  <div><dt className="text-slate-500">当前仓位</dt><dd>{paper.data.summary.open_positions}/2</dd></div>
                </dl>
                <div>
                  <h3 className="mb-2 font-medium">当前仓位</h3>
                  {paper.data.positions.length ? (
                    <ul className="space-y-2">
                      {paper.data.positions.map((position) => (
                        <li key={position.position_id} className="rounded-lg border border-slate-200 p-3">
                          {position.symbol} · {position.side === "long" ? "多" : "空"} · 名义 ${position.notional} · 保证金 ${position.margin_used}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-slate-500">暂无未平仓合约</p>
                  )}
                </div>
                <div>
                  <h3 className="mb-2 font-medium">最新自动决策</h3>
                  {paper.data.decisions.length ? (
                    <div className="rounded-lg bg-slate-50 p-3">
                      <div className="font-medium">{paper.data.decisions.at(-1)?.direction.toUpperCase()} · 置信度 {(Number(paper.data.decisions.at(-1)?.confidence ?? 0) * 100).toFixed(0)}%</div>
                      <ul className="mt-2 list-disc pl-5 text-slate-600">
                        {paper.data.decisions.at(-1)?.reasons.map((reason) => <li key={reason}>{reason}</li>)}
                      </ul>
                    </div>
                  ) : (
                    <p className="text-slate-500">暂无自动决策</p>
                  )}
                </div>
                <div>
                  <h3 className="mb-2 font-medium">风控日志</h3>
                  {paper.data.riskEvents.length ? (
                    <ul className="max-h-36 space-y-1 overflow-auto">
                      {paper.data.riskEvents.slice(-10).reverse().map((event) => (
                        <li key={event.request_id} className={event.accepted ? "text-emerald-600" : "text-rose-600"}>
                          {event.action} · {event.symbol} · {event.accepted ? "通过" : `拒绝：${event.reason ?? "未知"}`}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-slate-500">暂无风控事件</p>
                  )}
                </div>
                <div className="text-slate-500">
                  决策平均 {paper.data.latency.decision_latency_avg_ms ?? "—"}ms · P95 {paper.data.latency.decision_latency_p95_ms ?? "—"}ms · RTT {paper.data.latency.exchange_rtt_avg_ms ?? "—"}ms
                </div>
              </div>
            ) : paper.state === "error" ? (
              <p className="text-sm text-rose-600">{paper.message}</p>
            ) : (
              <StateMessage state={paper.state} />
            )}
          </Panel>

          <Panel title="订单结果">
            <div className="mb-4 flex gap-2">
              {(["submit", "cancel", "query"] as OrderAction[]).map((action) => (
                <button key={action} type="button" className={`rounded-md px-3 py-1.5 text-sm ${orderAction === action ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setOrderAction(action)}>
                  {action === "submit" ? "下单" : action === "cancel" ? "撤单" : "查询"}
                </button>
              ))}
            </div>
            <form className="grid gap-3 sm:grid-cols-2" onSubmit={(event) => { event.preventDefault(); void runOrder(orderAction); }}>
              {orderAction === "submit" ? (
                <>
                  <label className="text-sm">
                    <span className="mb-1 block">数量</span>
                    <input required className="w-full rounded-md border border-slate-300 px-3 py-2" value={orderQuantity} onChange={(event) => setOrderQuantity(event.target.value)} />
                  </label>
                  <label className="text-sm">
                    <span className="mb-1 block">限价（空为市价）</span>
                    <input className="w-full rounded-md border border-slate-300 px-3 py-2" value={orderPrice} onChange={(event) => setOrderPrice(event.target.value)} />
                  </label>
                </>
              ) : (
                <label className="text-sm sm:col-span-2">
                  <span className="mb-1 block">订单 ID</span>
                  <input required className="w-full rounded-md border border-slate-300 px-3 py-2" value={orderId} onChange={(event) => setOrderId(event.target.value)} />
                </label>
              )}
              <button type="submit" className="rounded-md bg-blue-600 px-4 py-2 text-sm text-white sm:col-span-2">执行</button>
            </form>
            {order.state === "ready" ? (
              <dl className="mt-5 grid grid-cols-2 gap-3 text-sm">
                <dt>订单 ID</dt><dd className="break-all">{order.data.order_id}</dd>
                <dt>状态</dt><dd>{order.data.status}</dd>
                <dt>已成交数量</dt><dd>{format(order.data.filled_quantity)}</dd>
                <dt>均价</dt><dd>{format(order.data.average_fill_price)}</dd>
                <dt>原因</dt><dd>{format(order.data.reason)}</dd>
              </dl>
            ) : order.state === "error" ? (
              <p className="mt-5 text-sm text-rose-600">{order.message}</p>
            ) : (
              <div className="mt-5"><StateMessage state={order.state} /></div>
            )}
          </Panel>
        </div>
      </div>
    </main>
  );
}
