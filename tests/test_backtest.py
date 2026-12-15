"""Unit tests for the backtest module (stdlib unittest, pytest-compatible)."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backtest import BacktestConfig, BacktestEngine
from app.backtest.api import create_router as backtest_router
from app.backtest.fees import FlatBpsFeeModel, FixedBpsSlippageModel
from app.backtest.matching import Bar, MatchingEngine
from app.backtest.metrics import build_equity_curve, compute_metrics
from app.backtest.models import TradeRecord
from app.backtest.store import InMemoryBacktestStore, JsonFileBacktestStore
from app.backtest.sweep import compare, run_sweep
from app.domain.models import Candle

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_candles(prices: list[float], symbol: str = "BTCUSDT") -> list[Candle]:
    return [
        Candle(
            symbol=symbol,
            interval="1m",
            open_time=START + timedelta(minutes=i),
            open=Decimal(str(price)),
            high=Decimal(str(price)),
            low=Decimal(str(price)),
            close=Decimal(str(price)),
            volume=Decimal("1"),
            closed=True,
        )
        for i, price in enumerate(prices)
    ]


def uptrend(n: int = 80) -> list[float]:
    return [100.0 + 2.0 * i for i in range(n)]


def make_engine() -> BacktestEngine:
    return BacktestEngine(store=InMemoryBacktestStore())


class FeeAndMatchingTests(unittest.TestCase):
    def test_flat_bps_fee(self):
        self.assertAlmostEqual(FlatBpsFeeModel(10).charge(1000), 1.0)
        self.assertAlmostEqual(FlatBpsFeeModel(0).charge(1000), 0.0)

    def test_slippage_direction(self):
        model = FixedBpsSlippageModel(10)
        self.assertAlmostEqual(model.buy_price(100), 100.1)
        self.assertAlmostEqual(model.sell_price(100), 99.9)

    def test_market_fill_uses_open_with_slippage(self):
        matcher = MatchingEngine(
            fee_model=FlatBpsFeeModel(10),
            slippage_model=FixedBpsSlippageModel(10),
            fill_mode="market",
        )
        bar = Bar(open=100, high=110, low=90, close=105)
        fill = matcher.fill("buy", signal_price=105, bar=bar, quantity=2)
        self.assertIsNotNone(fill)
        self.assertAlmostEqual(fill.price, 100.1)
        self.assertAlmostEqual(fill.fee, 100.1 * 2 * 0.001)

    def test_limit_fill_touched_and_missed(self):
        matcher = MatchingEngine(
            fee_model=FlatBpsFeeModel(0),
            slippage_model=FixedBpsSlippageModel(0),
            fill_mode="limit",
            limit_offset_bps=100,  # 1%
        )
        touched = Bar(open=99, high=101, low=98, close=100)
        missed = Bar(open=105, high=110, low=104, close=108)
        self.assertIsNotNone(matcher.fill("buy", 100, touched, 1))
        self.assertIsNone(matcher.fill("buy", 100, missed, 1))

    def test_zero_quantity_has_no_fill(self):
        matcher = MatchingEngine()
        self.assertIsNone(matcher.fill("buy", 100, Bar(100, 100, 100, 100), 0))


class MetricsTests(unittest.TestCase):
    def test_equity_curve_and_max_drawdown(self):
        points, max_dd = build_equity_curve(
            ["t0", "t1", "t2", "t3"], [100.0, 110.0, 99.0, 108.9]
        )
        self.assertAlmostEqual(max_dd, 0.1)
        self.assertAlmostEqual(points[2].drawdown, 0.1)
        self.assertEqual(points[-1].equity, 108.9)

    def test_metrics_from_known_series(self):
        win = TradeRecord(
            symbol="BTCUSDT", side="long", entry_time="t0", exit_time="t1",
            entry_price=100, exit_price=110, quantity=1,
            gross_pnl=10, fee=1, net_pnl=9, return_pct=0.09, exit_reason="test",
        )
        loss = TradeRecord(
            symbol="BTCUSDT", side="long", entry_time="t2", exit_time="t3",
            entry_price=100, exit_price=95, quantity=1,
            gross_pnl=-5, fee=1, net_pnl=-6, return_pct=-0.06, exit_reason="test",
        )
        metrics = compute_metrics(100, [100.0, 108.89], [win, loss], "1d", 0.1)
        self.assertAlmostEqual(metrics.total_return, 0.0889, places=4)
        self.assertAlmostEqual(metrics.max_drawdown, 0.1)
        self.assertEqual(metrics.trade_count, 2)
        self.assertEqual(metrics.winning_trades, 1)
        self.assertAlmostEqual(metrics.win_rate, 0.5)
        self.assertAlmostEqual(metrics.profit_factor, 1.5)

    def test_no_trades_gives_zero_win_rate(self):
        metrics = compute_metrics(100, [100.0, 100.0], [], "1m", 0.0)
        self.assertEqual(metrics.win_rate, 0.0)
        self.assertEqual(metrics.trade_count, 0)


class EngineTests(unittest.TestCase):
    def test_result_is_reproducible(self):
        candles = make_candles(uptrend())
        config = BacktestConfig(strategy_name="trend_following", symbol="BTCUSDT")
        engine = make_engine()
        first = engine.run(config, candles)
        second = engine.run(config, candles)
        self.assertEqual(first.run_id, second.run_id)
        self.assertEqual(first.to_dict(), second.to_dict())

    def test_different_params_produce_different_run_id(self):
        candles = make_candles(uptrend())
        engine = make_engine()
        a = engine.run(BacktestConfig("trend_following", "BTCUSDT", strategy_params={"fast_period": 5, "slow_period": 20}), candles)
        b = engine.run(BacktestConfig("trend_following", "BTCUSDT", strategy_params={"fast_period": 9, "slow_period": 21}), candles)
        self.assertNotEqual(a.run_id, b.run_id)

    def test_execution_happens_at_next_bar_open(self):
        candles = make_candles(uptrend())
        engine = make_engine()
        result = engine.run(
            BacktestConfig("trend_following", "BTCUSDT", fee_bps=0, slippage_bps=0), candles
        )
        self.assertTrue(result.trades)
        entry_times = {trade.entry_time for trade in result.trades}
        for index, candle in enumerate(candles[:-1]):
            if candle.open_time.isoformat() in entry_times:
                # Signals are decided on a completed bar and filled at the
                # next bar's open, so the recorded entry bar opens at the fill
                # price (fees/slippage are zero in this test).
                fills_at_this_time = [
                    trade for trade in result.trades
                    if trade.entry_time == candle.open_time.isoformat()
                ]
                self.assertTrue(
                    all(
                        abs(trade.entry_price - float(candle.open)) < 1e-4
                        for trade in fills_at_this_time
                    )
                )
                return
        self.fail("no entry found at an expected bar")

    def test_higher_fee_lowers_final_equity(self):
        candles = make_candles(uptrend())
        engine = make_engine()
        cheap = engine.run(BacktestConfig("trend_following", "BTCUSDT", fee_bps=0, slippage_bps=0), candles)
        pricey = engine.run(BacktestConfig("trend_following", "BTCUSDT", fee_bps=100, slippage_bps=0), candles)
        self.assertLess(pricey.metrics.final_equity, cheap.metrics.final_equity)

    def test_allow_short_false_has_no_short_trades(self):
        candles = make_candles([220.0 - 2.0 * i for i in range(80)])
        engine = make_engine()
        result = engine.run(
            BacktestConfig("trend_following", "BTCUSDT", allow_short=False), candles
        )
        self.assertTrue(all(trade.side != "short" for trade in result.trades))

    def test_warmup_reduces_signal_count(self):
        candles = make_candles(uptrend())
        engine = make_engine()
        warmed = engine.run(BacktestConfig("trend_following", "BTCUSDT", warmup_bars=30), candles)
        self.assertEqual(warmed.signal_count, len(candles) - 30)

    def test_empty_candles_returns_empty_result(self):
        result = make_engine().run(BacktestConfig("trend_following", "BTCUSDT"), [])
        self.assertEqual(result.equity_curve, [])
        self.assertEqual(result.metrics.bars, 0)
        self.assertEqual(result.metrics.final_equity, 10_000.0)

    def test_limit_mode_runs(self):
        candles = make_candles(uptrend())
        result = make_engine().run(
            BacktestConfig("trend_following", "BTCUSDT", fill_mode="limit"), candles
        )
        self.assertEqual(result.metrics.bars, len(candles))

    def test_reuses_live_strategy_engine(self):
        from app.strategy.engine import StrategyEngine

        shared = StrategyEngine()
        engine = BacktestEngine(strategy_engine=shared, store=InMemoryBacktestStore())
        engine.run(BacktestConfig("trend_following", "BTCUSDT"), make_candles(uptrend()))
        self.assertIn("trend_following", [item["name"] for item in shared.list_configs()])


class StoreAndSweepTests(unittest.TestCase):
    def test_in_memory_store_crud_and_compare(self):
        store = InMemoryBacktestStore()
        first = make_engine().run(BacktestConfig("trend_following", "BTCUSDT"), make_candles(uptrend()))
        second = make_engine().run(BacktestConfig("mean_reversion", "BTCUSDT"), make_candles(uptrend()))
        store.save(first)
        store.save(second)
        self.assertEqual(store.get(first.run_id).run_id, first.run_id)
        self.assertEqual(len(store.list()), 2)
        summary = store.compare([first.run_id, second.run_id])
        self.assertEqual(summary["count"], 2)
        self.assertIn("sharpe_ratio", summary["best_by_metric"])

    def test_json_file_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.jsonl"
            result = make_engine().run(BacktestConfig("trend_following", "BTCUSDT"), make_candles(uptrend()))
            JsonFileBacktestStore(str(path)).save(result)
            reloaded = JsonFileBacktestStore(str(path))
            self.assertEqual(reloaded.get(result.run_id).to_dict(), result.to_dict())

    def test_sweep_runs_all_combinations_and_ranks(self):
        engine = make_engine()
        base = BacktestConfig("trend_following", "BTCUSDT")
        grid = {"fast_period": [5, 9], "slow_period": [20, 21]}
        results = run_sweep(engine, base, make_candles(uptrend()), grid)
        self.assertEqual(len(results), 4)
        self.assertGreaterEqual(results[0].metrics.total_return, results[-1].metrics.total_return)
        self.assertEqual(compare(results)["count"], 4)

    def test_sweep_rejects_unknown_rank_metric(self):
        with self.assertRaises(ValueError):
            run_sweep(
                make_engine(), BacktestConfig("trend_following", "BTCUSDT"),
                make_candles(uptrend()), {}, "bogus",
            )


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = BacktestEngine(store=InMemoryBacktestStore())
        app = FastAPI()
        app.include_router(backtest_router(self.engine), prefix="/api/v1")
        self.client = TestClient(app)
        self.prices = uptrend()
        self.payload = {
            "strategy_name": "trend_following",
            "symbol": "BTCUSDT",
            "candles": [
                {
                    "symbol": "BTCUSDT",
                    "interval": "1m",
                    "open_time": (START + timedelta(minutes=i)).isoformat(),
                    "open": str(price),
                    "high": str(price),
                    "low": str(price),
                    "close": str(price),
                    "volume": "1",
                }
                for i, price in enumerate(self.prices)
            ],
        }

    def test_health(self):
        response = self.client.get("/api/v1/backtests/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_run_and_query(self):
        created = self.client.post("/api/v1/backtests/run", json=self.payload)
        self.assertEqual(created.status_code, 200, created.text)
        run_id = created.json()["run_id"]
        fetched = self.client.get(f"/api/v1/backtests/{run_id}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json(), created.json())

    def test_list_and_compare(self):
        self.client.post("/api/v1/backtests/run", json=self.payload)
        listed = self.client.get("/api/v1/backtests")
        self.assertGreaterEqual(len(listed.json()), 1)
        run_id = listed.json()[0]["run_id"]
        compared = self.client.post("/api/v1/backtests/compare", json={"run_ids": [run_id]})
        self.assertEqual(compared.json()["count"], 1)

    def test_get_missing_run_returns_404(self):
        self.assertEqual(self.client.get("/api/v1/backtests/missing").status_code, 404)

    def test_unknown_strategy_returns_400(self):
        payload = dict(self.payload, strategy_name="does_not_exist")
        self.assertEqual(self.client.post("/api/v1/backtests/run", json=payload).status_code, 400)

    def test_sweep_endpoint(self):
        payload = dict(self.payload, param_grid={"fast_period": [5, 9], "slow_period": [20, 21]})
        response = self.client.post("/api/v1/backtests/sweep", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["results"]), 4)


if __name__ == "__main__":
    unittest.main()
