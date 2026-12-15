"""Backtest driver: strategy decisions in, reproducible performance out.

The strategy is executed through ``StrategyEngine.run`` -- the same method live
trading calls -- so strategy code is never duplicated for backtesting. Signals
from a completed bar are filled at the *next* bar, which keeps the simulation
free of look-ahead bias.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from app.backtest.fees import FlatBpsFeeModel, FixedBpsSlippageModel
from app.backtest.matching import Bar, Fill, MatchingEngine, SimulatedPosition
from app.backtest.metrics import build_equity_curve, compute_metrics
from app.backtest.models import (
    BacktestConfig,
    BacktestResult,
    StrategySide,
    TradeRecord,
    _r,
)
from app.backtest.store import BacktestStore, InMemoryBacktestStore
from app.domain.models import Candle
from app.strategy.engine import StrategyEngine
from app.strategy.types import PositionState, StrategyConfig, StrategyInput

_QTY_EPS = 1e-12


class _Broker:
    """Simulated cash ledger, position and realized-trade log."""

    def __init__(self, cash: float, matcher: MatchingEngine, symbol: str) -> None:
        self.cash = cash
        self.matcher = matcher
        self.symbol = symbol
        self.position = SimulatedPosition()
        self.trades: list[TradeRecord] = []
        self.now = ""

    def equity(self, price: float) -> float:
        position = self.position
        if position.side == "long":
            return self.cash + position.quantity * price
        if position.side == "short":
            return self.cash - position.quantity * price
        return self.cash

    def rebalance(
        self,
        side: StrategySide,
        weight: float,
        leverage: float,
        bar: Bar,
        signal_price: float,
        reason: str,
        config: BacktestConfig,
    ) -> None:
        """Move the simulated position toward the strategy's target weight."""
        if side == "short" and not config.allow_short:
            side = "flat"
        weight = min(max(float(weight), 0.0), config.max_weight)
        equity = self.equity(bar.open)
        target_qty = (
            equity * weight * float(leverage or 1.0) / bar.open
            if side != "flat" and bar.open > 0
            else 0.0
        )

        current = self.position
        if current.side != "flat" and side != current.side:
            self.close(bar, signal_price, reason)

        if target_qty <= _QTY_EPS:
            if self.position.side != "flat":
                self.close(bar, signal_price, reason)
            return

        if self.position.side == "flat":
            fill = self._buy(target_qty, bar, signal_price) if side == "long" else self._sell(target_qty, bar, signal_price)
            if fill is not None and self.position.side != "flat":
                self.position.entry_time = self.now
            return

        delta = target_qty - self.position.quantity
        if delta > _QTY_EPS:
            if self.position.side == "long":
                self._buy(delta, bar, signal_price)
            else:
                self._sell(delta, bar, signal_price)
        elif delta < -_QTY_EPS:
            self._reduce(-delta, bar, signal_price, reason)

    def close(self, bar: Bar, signal_price: float, reason: str) -> None:
        position = self.position
        if position.side == "flat":
            return
        quantity = position.quantity
        fill = (
            self.matcher.fill("sell", signal_price, bar, quantity)
            if position.side == "long"
            else self.matcher.fill("buy", signal_price, bar, quantity)
        )
        if fill is None:
            return
        if position.side == "long":
            self.cash += fill.notional - fill.fee
        else:
            self.cash -= fill.notional + fill.fee
        self._record_trade(position.side, position, fill, quantity, reason)
        self._reset_position()

    def _reduce(self, quantity: float, bar: Bar, signal_price: float, reason: str) -> None:
        position = self.position
        close_qty = min(quantity, position.quantity)
        if close_qty <= _QTY_EPS:
            return
        fill = (
            self.matcher.fill("sell", signal_price, bar, close_qty)
            if position.side == "long"
            else self.matcher.fill("buy", signal_price, bar, close_qty)
        )
        if fill is None:
            return
        if position.side == "long":
            self.cash += fill.notional - fill.fee
        else:
            self.cash -= fill.notional + fill.fee
        self._record_trade(position.side, position, fill, close_qty, reason)
        remaining = position.quantity - close_qty
        if remaining <= _QTY_EPS:
            self._reset_position()
        else:
            kept = remaining / position.quantity
            position.quantity = remaining
            position.entry_fee *= kept

    def _buy(self, quantity: float, bar: Bar, signal_price: float) -> Fill | None:
        fill = self.matcher.fill("buy", signal_price, bar, quantity)
        if fill is None:
            return None
        self.cash -= fill.notional + fill.fee
        position = self.position
        if position.side == "short":
            self._record_trade("short", position, fill, position.quantity, "buy to cover")
            self._reset_position()
            return fill
        if position.side == "flat":
            position.side = "long"
            position.quantity = fill.quantity
            position.entry_price = fill.price
            position.entry_fee = fill.fee
        else:
            cost = position.entry_price * position.quantity + fill.notional
            position.quantity += fill.quantity
            position.entry_price = cost / position.quantity
            position.entry_fee += fill.fee
        return fill

    def _sell(self, quantity: float, bar: Bar, signal_price: float) -> Fill | None:
        fill = self.matcher.fill("sell", signal_price, bar, quantity)
        if fill is None:
            return None
        self.cash += fill.notional - fill.fee
        position = self.position
        if position.side == "long":
            self._record_trade("long", position, fill, position.quantity, "sell to close")
            self._reset_position()
            return fill
        if position.side == "flat":
            position.side = "short"
            position.quantity = fill.quantity
            position.entry_price = fill.price
            position.entry_fee = fill.fee
        else:
            cost = position.entry_price * position.quantity + fill.notional
            position.quantity += fill.quantity
            position.entry_price = cost / position.quantity
            position.entry_fee += fill.fee
        return fill

    def _record_trade(
        self,
        side: StrategySide,
        position: SimulatedPosition,
        fill: Fill,
        close_qty: float,
        reason: str,
    ) -> None:
        if close_qty <= _QTY_EPS or position.quantity <= _QTY_EPS:
            return
        ratio = close_qty / position.quantity
        entry_fee = position.entry_fee * ratio
        exit_fee = fill.fee * ratio
        gross = (
            (fill.price - position.entry_price) * close_qty
            if side == "long"
            else (position.entry_price - fill.price) * close_qty
        )
        fee = entry_fee + exit_fee
        net = gross - fee
        base = position.entry_price * close_qty
        self.trades.append(
            TradeRecord(
                symbol=self.symbol,
                side=side,
                entry_time=position.entry_time,
                exit_time=self.now,
                entry_price=_r(position.entry_price),
                exit_price=_r(fill.price),
                quantity=_r(close_qty),
                gross_pnl=_r(gross),
                fee=_r(fee),
                net_pnl=_r(net),
                return_pct=_r(net / base if base > 0 else 0.0, 6),
                exit_reason=reason,
            )
        )

    def _reset_position(self) -> None:
        self.position = SimulatedPosition()


class BacktestEngine:
    """Runs a strategy over historical candles and stores reproducible output."""

    def __init__(
        self,
        strategy_engine: StrategyEngine | None = None,
        store: BacktestStore | None = None,
    ) -> None:
        self.engine = strategy_engine or StrategyEngine()
        self.store = store or InMemoryBacktestStore()

    def run(self, config: BacktestConfig, candles: Sequence[Candle]) -> BacktestResult:
        if not candles:
            return self._empty_result(config)

        # Reset the managed strategy to this run's params through the same
        # lifecycle live trading uses (create -> start -> run).
        self.engine.create(
            config.strategy_name,
            StrategyConfig(name=config.strategy_name, params=dict(config.strategy_params)),
        )
        self.engine.start(config.strategy_name)

        matcher = MatchingEngine(
            fee_model=FlatBpsFeeModel(config.fee_bps),
            slippage_model=FixedBpsSlippageModel(config.slippage_bps),
            fill_mode=config.fill_mode,
            limit_offset_bps=config.limit_offset_bps,
        )
        broker = _Broker(float(config.initial_capital), matcher, config.symbol)

        timestamps: list[str] = []
        equity_values: list[float] = []
        pending: tuple[StrategySide, float, float, float, str] | None = None
        signal_count = 0

        for index, candle in enumerate(candles):
            bar = Bar(
                open=float(candle.open),
                high=float(candle.high),
                low=float(candle.low),
                close=float(candle.close),
            )
            timestamp = candle.open_time.isoformat()
            broker.now = timestamp

            # Execute the previous bar's decision at this bar's opening price.
            if pending is not None:
                side, weight, leverage, signal_price, reason = pending
                broker.rebalance(side, weight, leverage, bar, signal_price, reason, config)
                pending = None

            equity_values.append(broker.equity(bar.close))
            timestamps.append(timestamp)

            if index < config.warmup_bars:
                continue

            equity = equity_values[-1]
            current_position: PositionState | None = None
            if broker.position.side != "flat" and equity > 0:
                current_position = PositionState(
                    side=broker.position.side,
                    weight=broker.position.quantity * bar.close / equity,
                    entry_price=broker.position.entry_price,
                )

            signal = self.engine.run(
                config.strategy_name,
                StrategyInput(
                    symbol=config.symbol,
                    candles=list(candles[: index + 1]),
                    params=dict(config.strategy_params),
                    current_position=current_position,
                    account_equity=equity,
                    as_of=candle.open_time,
                ),
            )
            if signal is not None:
                signal_count += 1
                pending = (
                    signal.suggestion.side,
                    float(signal.suggestion.target_weight),
                    float(signal.suggestion.leverage or 1.0),
                    bar.close,
                    signal.reason,
                )

        equity_curve, max_drawdown = build_equity_curve(timestamps, equity_values)
        metrics = compute_metrics(
            config.initial_capital, equity_values, broker.trades, config.interval, max_drawdown
        )
        result = BacktestResult(
            run_id=self.run_id(config, candles),
            config=config.to_dict(),
            metrics=metrics,
            equity_curve=equity_curve,
            trades=list(broker.trades),
            signal_count=signal_count,
            as_of=candles[-1].open_time.isoformat(),
        )
        self.store.save(result)
        return result

    @staticmethod
    def run_id(config: BacktestConfig, candles: Sequence[Candle]) -> str:
        """Stable fingerprint of the exact config + candles that produced a run."""
        fingerprint = [
            [candle.symbol, candle.interval, candle.open_time.isoformat(), str(candle.close)]
            for candle in candles
        ]
        payload = {"config": config.to_dict(), "candles": fingerprint}
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()[:16]

    def _empty_result(self, config: BacktestConfig) -> BacktestResult:
        metrics = compute_metrics(config.initial_capital, [], [], config.interval, 0.0)
        result = BacktestResult(
            run_id=self.run_id(config, []),
            config=config.to_dict(),
            metrics=metrics,
            equity_curve=[],
            trades=[],
            signal_count=0,
            as_of="",
        )
        self.store.save(result)
        return result
