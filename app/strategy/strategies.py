"""First-version example strategies: trend following and mean reversion."""

from __future__ import annotations

from app.strategy.base import Strategy, register_strategy
from app.strategy.indicators import ema, zscore
from app.strategy.types import PositionSuggestion, Signal, StrategyInput


def _flat_signal(inp: StrategyInput, name: str, version: str, reason: str) -> Signal:
    return Signal(
        symbol=inp.symbol,
        direction="hold",
        strength=0.0,
        reason=reason,
        suggestion=PositionSuggestion(side="flat", target_weight=0.0, note=reason),
        strategy_name=name,
        strategy_version=version,
    )


@register_strategy
class TrendFollowingStrategy(Strategy):
    """双均线趋势跟踪：快 EMA 上穿慢 EMA 做多，下穿做空（可关闭做空）。"""

    name = "trend_following"
    version = "1.0.0"
    description = "Dual-EMA trend following with long/short/hold signals."

    @classmethod
    def default_params(cls) -> dict[str, object]:
        return {
            "fast_period": 9,
            "slow_period": 21,
            "base_weight": 0.5,
            "strength_scale": 30.0,
            "allow_short": True,
        }

    def validate(self, params: dict[str, object]) -> None:
        if int(params["fast_period"]) >= int(params["slow_period"]):
            raise ValueError("fast_period must be smaller than slow_period")
        if not 0 < float(params["base_weight"]) <= 1:
            raise ValueError("base_weight must be in (0, 1]")

    def compute_signal(self, strategy_input: StrategyInput) -> Signal:
        params = self.effective_params(strategy_input.params)
        closes = strategy_input.closes()
        fast_period = int(params["fast_period"])
        slow_period = int(params["slow_period"])

        fast = ema(closes, fast_period)
        slow = ema(closes, slow_period)
        if fast is None or slow is None or slow == 0:
            return _flat_signal(
                strategy_input, self.name, self.version,
                f"insufficient candles for EMA({fast_period}/{slow_period})",
            )

        spread = (fast - slow) / slow
        if abs(spread) < 1e-9:
            return _flat_signal(strategy_input, self.name, self.version, "EMA crossover neutral")

        if spread > 0:
            direction, side = "long", "long"
        else:
            if not params["allow_short"]:
                return _flat_signal(strategy_input, self.name, self.version, "short disabled by config")
            direction, side = "short", "short"

        strength = min(1.0, abs(spread) * float(params["strength_scale"]))
        target_weight = round(float(params["base_weight"]) * strength, 4)
        return Signal(
            symbol=strategy_input.symbol,
            direction=direction,
            strength=round(strength, 6),
            reason=f"EMA{fast_period}={fast:.4f} {'>' if spread > 0 else '<'} EMA{slow_period}={slow:.4f}",
            suggestion=PositionSuggestion(
                side=side,
                target_weight=target_weight,
                leverage=1.0,
                note="trend-following entry",
            ),
            strategy_name=self.name,
            strategy_version=self.version,
            metadata={"spread": round(spread, 6)},
        )


@register_strategy
class MeanReversionStrategy(Strategy):
    """均值回归：价格偏离 N 期均值超过阈值时反向，回归后给出平仓建议。"""

    name = "mean_reversion"
    version = "1.0.0"
    description = "Z-score mean reversion with entry/exit thresholds."

    @classmethod
    def default_params(cls) -> dict[str, object]:
        return {
            "lookback": 20,
            "entry_z": 1.5,
            "exit_z": 0.5,
            "base_weight": 0.4,
            "allow_short": True,
        }

    def validate(self, params: dict[str, object]) -> None:
        if int(params["lookback"]) < 2:
            raise ValueError("lookback must be at least 2")
        if float(params["entry_z"]) <= float(params["exit_z"]):
            raise ValueError("entry_z must be greater than exit_z")
        if not 0 < float(params["base_weight"]) <= 1:
            raise ValueError("base_weight must be in (0, 1]")

    def compute_signal(self, strategy_input: StrategyInput) -> Signal:
        params = self.effective_params(strategy_input.params)
        closes = strategy_input.closes()
        lookback = int(params["lookback"])
        entry_z = float(params["entry_z"])
        exit_z = float(params["exit_z"])

        score = zscore(closes, lookback)
        if score is None:
            return _flat_signal(
                strategy_input, self.name, self.version,
                f"insufficient candles for z-score({lookback})",
            )

        current = strategy_input.current_position
        if current is not None and current.side != "flat" and abs(score) < exit_z:
            return _flat_signal(
                strategy_input, self.name, self.version,
                f"z-score {score:.2f} normalized -- suggest exit",
            )

        if score >= entry_z:
            if not params["allow_short"]:
                return _flat_signal(strategy_input, self.name, self.version, "short disabled by config")
            direction, side = "short", "short"
        elif score <= -entry_z:
            direction, side = "long", "long"
        else:
            return _flat_signal(
                strategy_input, self.name, self.version,
                f"z-score {score:.2f} within neutral band",
            )

        strength = min(1.0, abs(score) / entry_z)
        target_weight = round(float(params["base_weight"]) * strength, 4)
        return Signal(
            symbol=strategy_input.symbol,
            direction=direction,
            strength=round(strength, 6),
            reason=f"z-score {score:.2f} crossed {'+' if score > 0 else '-'}{entry_z}",
            suggestion=PositionSuggestion(
                side=side,
                target_weight=target_weight,
                leverage=1.0,
                note="mean-reversion entry",
            ),
            strategy_name=self.name,
            strategy_version=self.version,
            metadata={"zscore": round(score, 6)},
        )
