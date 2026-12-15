"""Unit tests for the reusable strategy engine (stdlib unittest, pytest-compatible)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domain.models import Candle
from app.strategy.adapters import BacktestStrategyAdapter
from app.strategy.base import Strategy, register_strategy, strategy_registry
from app.strategy.engine import StrategyEngine
from app.strategy.indicators import ema, sma, zscore
from app.strategy.strategies import MeanReversionStrategy, TrendFollowingStrategy
from app.strategy.types import (
    PositionState,
    PositionSuggestion,
    Signal,
    StrategyConfig,
    StrategyInput,
)


def make_candles(prices, symbol="BTCUSDT", interval="1m"):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        Candle(
            symbol=symbol,
            interval=interval,
            open_time=start + timedelta(minutes=i),
            open=Decimal(str(price)),
            high=Decimal(str(price)),
            low=Decimal(str(price)),
            close=Decimal(str(price)),
            volume=Decimal("1"),
            closed=True,
        )
        for i, price in enumerate(prices)
    ]


def uptrend(n=60):
    return [100.0 + 2.0 * i for i in range(n)]


def downtrend(n=60):
    return [220.0 - 2.0 * i for i in range(n)]


class IndicatorTests(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(sma([1, 2, 3, 4, 5], 3), 4.0)
        self.assertIsNone(sma([1, 2], 3))

    def test_ema(self):
        value = ema(list(range(1, 11)), 3)
        self.assertIsNotNone(value)
        self.assertGreater(value, 5.0)
        self.assertIsNone(ema([1, 2], 3))

    def test_zscore(self):
        stable = [100.0] * 30 + [130.0]
        self.assertGreater(zscore(stable, 20), 1.0)
        self.assertIsNone(zscore([100.0] * 5, 20))
        self.assertIsNone(zscore([100.0] * 30, 20))  # zero variance -> undefined


class StrategyTests(unittest.TestCase):
    def test_trend_strategy_signals(self):
        strategy = TrendFollowingStrategy()
        strategy.configure()
        self.assertEqual(strategy.compute_signal(StrategyInput("BTCUSDT", make_candles(uptrend()))).direction, "long")
        self.assertEqual(strategy.compute_signal(StrategyInput("BTCUSDT", make_candles(downtrend()))).direction, "short")
        short = strategy.compute_signal(StrategyInput("BTCUSDT", make_candles([100, 101, 102])))
        self.assertEqual(short.direction, "hold")

    def test_trend_strategy_no_short_config(self):
        strategy = TrendFollowingStrategy()
        strategy.configure({"allow_short": False})
        signal = strategy.compute_signal(StrategyInput("BTCUSDT", make_candles(downtrend())))
        self.assertEqual(signal.direction, "hold")
        self.assertEqual(signal.suggestion.side, "flat")

    def test_mean_reversion_signals(self):
        strategy = MeanReversionStrategy()
        strategy.configure()
        stable = [100.0 + (i % 3) - 1 for i in range(40)]
        spike = strategy.compute_signal(StrategyInput("BTCUSDT", make_candles(stable + [130.0])))
        drop = strategy.compute_signal(StrategyInput("BTCUSDT", make_candles(stable + [70.0])))
        neutral = strategy.compute_signal(StrategyInput("BTCUSDT", make_candles(stable)))
        self.assertEqual(spike.direction, "short")
        self.assertEqual(drop.direction, "long")
        self.assertEqual(neutral.direction, "hold")

    def test_mean_reversion_exit_suggestion(self):
        strategy = MeanReversionStrategy()
        strategy.configure()
        stable = [100.0 + (i % 3) - 1 for i in range(40)]
        inp = StrategyInput(
            "BTCUSDT",
            make_candles(stable + [100.0]),
            current_position=PositionState(side="long", weight=0.4, entry_price=95.0),
        )
        signal = strategy.compute_signal(inp)
        self.assertEqual(signal.direction, "hold")
        self.assertIn("exit", signal.reason)

    def test_per_run_param_override(self):
        strategy = MeanReversionStrategy()
        strategy.configure()
        stable = [100.0 + (i % 3) - 1 for i in range(40)]
        inp = StrategyInput("BTCUSDT", make_candles(stable + [110.0]), params={"entry_z": 0.5})
        self.assertEqual(strategy.compute_signal(inp).direction, "short")

    def test_signal_is_standardized(self):
        signal = TrendFollowingStrategy().compute_signal(
            StrategyInput("BTCUSDT", make_candles(uptrend()))
        )
        data = signal.to_dict()
        for key in (
            "symbol", "direction", "strength", "reason", "suggestion",
            "strategy_name", "strategy_version", "generated_at", "metadata",
        ):
            self.assertIn(key, data)
        self.assertEqual(data["suggestion"]["side"], "long")
        self.assertIsInstance(signal.suggestion, PositionSuggestion)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = StrategyEngine()

    def test_lifecycle_and_signals(self):
        self.engine.create("trend_following")
        self.assertEqual(self.engine.describe("trend_following")["status"], "stopped")
        self.engine.start("trend_following")
        self.assertEqual(self.engine.describe("trend_following")["status"], "running")
        signal = self.engine.run(
            "trend_following", StrategyInput("BTCUSDT", make_candles(uptrend()))
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.direction, "long")
        self.engine.stop("trend_following")
        self.assertEqual(self.engine.describe("trend_following")["status"], "stopped")

    def test_events_and_disabled_skip(self):
        self.engine.create("trend_following")
        self.engine.start("trend_following")
        inp = StrategyInput("BTCUSDT", make_candles(uptrend()))
        self.engine.run("trend_following", inp)
        self.engine.enable("trend_following", False)
        self.assertIsNone(self.engine.run("trend_following", inp))
        events = self.engine.events()
        self.assertEqual(events[0]["status"], "skipped_disabled")
        self.assertEqual(events[1]["status"], "ok")
        self.assertIn("latency_ms", events[0])

    def test_management_config(self):
        self.engine.create("mean_reversion", StrategyConfig(name="mean_reversion", enabled=True))
        self.engine.update_params("mean_reversion", {"entry_z": 2.0})
        self.assertEqual(self.engine.get_config("mean_reversion")["params"]["entry_z"], 2.0)
        self.assertIn("entry_z", self.engine.describe("mean_reversion")["params"])

    def test_error_is_recorded_and_engine_survives(self):
        @register_strategy
        class AlwaysFailsStrategy(Strategy):
            name = "always_fails_test"

            def compute_signal(self, strategy_input):
                raise RuntimeError("boom")

        self.engine.create("always_fails_test")
        self.engine.start("always_fails_test")
        self.assertIsNone(
            self.engine.run("always_fails_test", StrategyInput("BTCUSDT", make_candles(uptrend())))
        )
        self.assertEqual(self.engine.describe("always_fails_test")["status"], "error")
        self.assertEqual(self.engine.events()[0]["status"], "error")
        self.assertIn("boom", self.engine.events()[0]["error"])

    def test_lifecycle_hooks(self):
        calls = []

        @register_strategy
        class HookedStrategy(Strategy):
            name = "hooked_test"

            def on_start(self):
                calls.append("start")

            def on_stop(self):
                calls.append("stop")

            def compute_signal(self, strategy_input):
                return Signal(
                    symbol=strategy_input.symbol, direction="hold", strength=0.0,
                    reason="hooked", suggestion=PositionSuggestion("flat", 0.0),
                    strategy_name=self.name, strategy_version=self.version,
                )

        self.engine.create("hooked_test")
        self.engine.start("hooked_test")
        self.engine.stop("hooked_test")
        self.assertEqual(calls, ["start", "stop"])

    def test_health(self):
        health = self.engine.health()
        self.assertEqual(health["status"], "ok")
        self.assertGreaterEqual(health["registered_strategies"], 2)


class RegistryTests(unittest.TestCase):
    def test_new_strategy_needs_no_engine_change(self):
        before = set(strategy_registry())

        @register_strategy
        class BrandNewStrategy(Strategy):
            name = "brand_new_test"
            version = "9.9.9"

            def compute_signal(self, strategy_input):
                return Signal(
                    symbol=strategy_input.symbol, direction="hold", strength=0.0,
                    reason="new", suggestion=PositionSuggestion("flat", 0.0),
                    strategy_name=self.name, strategy_version=self.version,
                )

        self.assertIn("brand_new_test", strategy_registry())
        self.assertNotIn("brand_new_test", before)
        engine = StrategyEngine()
        engine.create("brand_new_test")
        engine.start("brand_new_test")
        signal = engine.run("brand_new_test", StrategyInput("BTCUSDT", make_candles(uptrend())))
        self.assertEqual(signal.strategy_version, "9.9.9")

    def test_duplicate_name_rejected(self):
        class DuplicateStrategy(Strategy):
            name = "trend_following"

        with self.assertRaises(ValueError):
            register_strategy(DuplicateStrategy)


class BacktestAdapterTests(unittest.TestCase):
    def test_adapter_reuses_same_strategy_path(self):
        engine = StrategyEngine()
        candles = make_candles(uptrend())
        adapter = BacktestStrategyAdapter(engine, "trend_following")
        signals = adapter.run(candles, "BTCUSDT")
        self.assertEqual(len(signals), len(candles))
        self.assertEqual(signals[-1].direction, "long")

        live = engine.run(
            "trend_following",
            StrategyInput("BTCUSDT", candles),
        )
        self.assertEqual(live.direction, signals[-1].direction)
        self.assertEqual(live.strength, signals[-1].strength)

    def test_adapter_records_events(self):
        engine = StrategyEngine()
        adapter = BacktestStrategyAdapter(engine, "mean_reversion")
        adapter.run(make_candles(uptrend()), "BTCUSDT", warmup=25)
        self.assertEqual(len(engine.events()), 35)


if __name__ == "__main__":
    unittest.main()
