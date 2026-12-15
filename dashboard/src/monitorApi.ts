import { ApiError } from "./api";

/** 账户权益曲线上的一个采样点。金额单位与账户基础货币一致（USDT）。 */
export type EquityPoint = {
  time: string;
  equity: number;
  realized: number;
  unrealized: number;
};

export type StrategyControlResult = {
  id: string;
  status: string;
};

export type EmergencyStopResult = {
  closed: number;
  message: string;
};

async function requestJson<T>(url: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      signal: AbortSignal.timeout(8000),
    });
  } catch {
    throw new ApiError("后端连接失败，请确认服务已启动", 0);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : typeof detail?.reason === "string"
          ? detail.reason
          : `HTTP ${response.status}`;
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as T;
}

/** 获取账户权益 / 盈亏历史。后端未实现时返回空数组，由前端展示空状态。 */
export async function fetchEquityHistory(baseUrl: string): Promise<EquityPoint[]> {
  try {
    return await requestJson<EquityPoint[]>(`${baseUrl}/account/equity-history`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return [];
    throw error;
  }
}

/** 启动或停止一个策略。关键操作，调用方必须二次确认。 */
export async function controlStrategy(
  baseUrl: string,
  strategyId: string,
  action: "start" | "stop",
): Promise<StrategyControlResult> {
  return requestJson<StrategyControlResult>(
    `${baseUrl}/strategies/${encodeURIComponent(strategyId)}/${action}`,
    { method: "POST" },
  );
}

/** 风控紧急关闭：一键平掉所有开放仓位并停止自动交易。 */
export async function emergencyStop(baseUrl: string): Promise<EmergencyStopResult> {
  return requestJson<EmergencyStopResult>(`${baseUrl}/auto/emergency-close`, {
    method: "POST",
  });
}
