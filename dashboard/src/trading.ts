export type TradingMode = "paper" | "live";

export type OrderSizingInput = {
  mode: TradingMode;
  availableBalance: number;
  leverage: number;
  price: number;
  fraction: number;
  maxNotionalUsd: number;
};

export function calculateLiveQuantity({
  availableBalance,
  leverage,
  price,
  fraction,
  maxNotionalUsd,
}: Omit<OrderSizingInput, "mode">) {
  if (!Number.isFinite(price) || price <= 0) return null;
  if (!Number.isFinite(availableBalance) || availableBalance <= 0) return null;
  if (!Number.isFinite(leverage) || leverage <= 0) return null;
  if (!Number.isFinite(fraction) || fraction <= 0) return null;

  const balanceNotional = availableBalance * leverage * fraction;
  if (!Number.isFinite(maxNotionalUsd) || maxNotionalUsd <= 0) return null;
  const notional = Math.min(balanceNotional, maxNotionalUsd);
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
    truncated: liveQuantity.notional >= input.maxNotionalUsd,
  };
}
