import { describe, expect, it } from "vitest";
import { calculateLiveQuantity, resolveOrderQuantity } from "./trading";

describe("calculateLiveQuantity", () => {
  it.each([0.1, 0.25, 0.5, 1.0])(
    "uses the smaller of balance and the configured cap at %s",
    (fraction) => {
      const result = calculateLiveQuantity({
        availableBalance: 10_000,
        leverage: 10,
        price: 45_000,
        fraction,
        maxNotionalUsd: 50,
      });

      expect(result?.notional).toBeLessThanOrEqual(50);
      expect(result?.quantity).toBeGreaterThan(0);
    },
  );

  it("clamps a high-balance ratio to the configured cap", () => {
    const result = calculateLiveQuantity({
      availableBalance: 10_000,
      leverage: 10,
      price: 45_000,
      fraction: 1,
      maxNotionalUsd: 50,
    });

    expect(result?.quantity).toBeCloseTo(50 / 45_000);
  });

  it("uses balance when it is below the configured cap", () => {
    const result = calculateLiveQuantity({
      availableBalance: 2,
      leverage: 10,
      price: 100,
      fraction: 0.1,
      maxNotionalUsd: 50,
    });

    expect(result?.notional).toBeCloseTo(2);
    expect(result?.quantity).toBeCloseTo(0.02);
  });
});

describe("resolveOrderQuantity", () => {
  it("does not alter paper sizing", () => {
    expect(
      resolveOrderQuantity({
        mode: "paper",
        availableBalance: 10_000,
        leverage: 10,
        price: 45_000,
        fraction: 1,
        maxNotionalUsd: 50,
      }),
    ).toEqual({ quantity: null, notional: null, truncated: false });
  });

  it("blocks live sizing from exceeding the configured cap", () => {
    const result = resolveOrderQuantity({
      mode: "live",
      availableBalance: 10_000,
      leverage: 10,
      price: 45_000,
      fraction: 1,
      maxNotionalUsd: 50,
    });

    expect(result).toEqual({
      quantity: 50 / 45_000,
      notional: 50,
      truncated: true,
    });
  });
});
