export const LIVE_MAX_NOTIONAL_USDT = 50;

export type TradingMode = "paper" | "live";

export type OrderSizingInput = {
  mode: TradingMode;
  availableBalance: number;
  leverage: number;
  price: number;
  fraction: number;
};

export function calculateLiveQuantity({
  availableBalance,
  leverage,
  price,
  fraction,
}: Omit<OrderSizingInput, "mode">) {
  if (!Number.isFinite(price) || price <= 0) return null;
  if (!Number.isFinite(availableBalance) || availableBalance <= 0) return null;
  if (!Number.isFinite(leverage) || leverage <= 0) return null;
  if (!Number.isFinite(fraction) || fraction <= 0) return null;

  const balanceNotional = availableBalance * leverage * fraction;
  const notional = Math.min(balanceNotional, LIVE_MAX_NOTIONAL_USDT);
  return { quantity: notional / price, notional };
}

export function resolveOrderQuantity(input: OrderSizingInput) {
  if (input.mode === "paper") {
    return { quantity: null, notional: null, truncated: false };
  }

  const liveQuantity = calculateLiveQuantity(input);
  if (!liveQuantity) return null;

  return {
    quantity: liveQuantity.quantity,
    notional: liveQuantity.notional,
    truncated: liveQuantity.notional >= LIVE_MAX_NOTIONAL_USDT,
  };
}
