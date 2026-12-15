from __future__ import annotations

import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.domain.models import (
    AccountSummary,
    Candle,
    PaperPosition,
    ProfessionalSignal,
    RiskEvent,
    Side,
    TradeRecord,
    utc_now,
)
from app.signals.engine import ProfessionalSignalEngine


MAX_NOTIONAL = Decimal("50")
MAX_OPEN_POSITIONS = 2
FEE_RATE = Decimal("0.0006")
SLIPPAGE_RATE = Decimal("0.0005")
PROFIT_TARGET = Decimal("0.02")
STOP_LOSS = Decimal("0.015")
MAX_DRAWDOWN = Decimal("0.05")
MIN_CONFIDENCE = Decimal("0.6")


class RiskRejectedError(RuntimeError):
    def __init__(self, reason: str, event: RiskEvent):
        super().__init__(reason)
        self.reason = reason
        self.event = event


class PaperTradingEngine:
    def __init__(self, initial_balance: Decimal = Decimal("1000")):
        self.initial_balance = initial_balance
        self.balance = initial_balance
        self.realized_pnl = Decimal("0")
        self.positions: dict[str, PaperPosition] = {}
        self.trades: list[TradeRecord] = []
        self.risk_events: list[RiskEvent] = []
        self.decisions: list[ProfessionalSignal] = []
        self.latencies_ms: list[float] = []
        self.rtt_ms: list[float] = []
        self.kill_switch = False
        self.blacklist: set[str] = {"BADUSDT"}
        self.signal_engine = ProfessionalSignalEngine()

    @property
    def open_positions(self) -> list[PaperPosition]:
        return [item for item in self.positions.values() if item.status == "open"]

    def evaluate(
        self,
        symbol: str,
        candles_by_interval: Mapping[str, Sequence[Candle]],
        derivatives=None,
        news: Sequence[NewsItem] | None = None,
    ) -> ProfessionalSignal:
        signal = self.signal_engine.evaluate(symbol, candles_by_interval, derivatives, news)
        self.decisions.append(signal)
        self.latencies_ms.append(signal.decision_latency_ms)
        return signal

    def _event(self, request_id: str, action: str, symbol: str, accepted: bool, reason: str | None, started: float) -> RiskEvent:
        event = RiskEvent(
            request_id=request_id,
            action=action,
            symbol=symbol,
            accepted=accepted,
            reason=reason,
            latency_ms=round((time.perf_counter() - started) * 1000, 3),
        )
        self.risk_events.append(event)
        return event

    def _reject(self, request_id: str, action: str, symbol: str, reason: str, started: float) -> None:
        event = self._event(request_id, action, symbol, False, reason, started)
        raise RiskRejectedError(reason, event)

    def open_position(
        self,
        symbol: str,
        side: Side,
        signal: ProfessionalSignal,
        reference_candles: Sequence[Candle],
        notional: Decimal | None = None,
        leverage: Decimal = Decimal("1"),
        exchange_rtt_ms: float | None = None,
    ) -> PaperPosition:
        request_id = uuid.uuid4().hex
        started = time.perf_counter()
        if exchange_rtt_ms is not None:
            self.rtt_ms.append(exchange_rtt_ms)
        if self.kill_switch:
            self._reject(request_id, "open", symbol, "kill switch enabled", started)
        if symbol in self.blacklist:
            self._reject(request_id, "open", symbol, "symbol blacklisted", started)
        if signal.symbol != symbol or signal.direction != side:
            self._reject(request_id, "open", symbol, "signal direction mismatch", started)
        if signal.confidence < float(MIN_CONFIDENCE):
            self._reject(request_id, "open", symbol, "signal confidence below 0.6", started)
        if not reference_candles:
            self._reject(request_id, "open", symbol, "market data missing", started)
        if not reference_candles[-1].closed:
            self._reject(request_id, "open", symbol, "latest candle not closed", started)
        if utc_now() - reference_candles[-1].open_time > timedelta(minutes=3):
            self._reject(request_id, "open", symbol, "market data stale", started)
        if len(self.open_positions) >= MAX_OPEN_POSITIONS:
            self._reject(request_id, "open", symbol, f"max {MAX_OPEN_POSITIONS} open positions", started)
        requested = notional if notional is not None else signal.recommended_amount
        if requested <= 0:
            self._reject(request_id, "open", symbol, "requested amount invalid", started)
        if requested > MAX_NOTIONAL:
            self._reject(request_id, "open", symbol, f"notional exceeds {MAX_NOTIONAL} USD hard cap", started)
        if leverage <= 0 or leverage > 20:
            self._reject(request_id, "open", symbol, "leverage outside 1-20", started)

        entry_price = reference_candles[-1].close
        if side == "long":
            entry_price *= Decimal("1") + SLIPPAGE_RATE
        else:
            entry_price *= Decimal("1") - SLIPPAGE_RATE
        quantity = (requested / entry_price).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        actual_notional = quantity * entry_price
        if actual_notional > MAX_NOTIONAL:
            quantity = (MAX_NOTIONAL / entry_price).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            actual_notional = quantity * entry_price
        fee = actual_notional * FEE_RATE
        position_id = uuid.uuid4().hex
        position = PaperPosition(
            position_id=position_id,
            symbol=symbol,
            side=side,
            entry_price=entry_price,
            quantity=quantity,
            notional=actual_notional,
            leverage=leverage,
            margin_used=actual_notional / leverage,
            opened_at=utc_now(),
            fees_paid=fee,
            slippage_cost=actual_notional * SLIPPAGE_RATE,
            last_price=reference_candles[-1].close,
        )
        self.positions[position_id] = position
        self.balance -= fee
        self._event(request_id, "open", symbol, True, None, started)
        return position

    def unrealized_pnl(self, price_by_symbol: Mapping[str, Decimal] | None = None) -> Decimal:
        prices = price_by_symbol or {}
        total = Decimal("0")
        for position in self.open_positions:
            price = prices.get(position.symbol, position.last_price)
            signed = Decimal("1") if position.side == "long" else Decimal("-1")
            total += (price - position.entry_price) * position.quantity * signed
        return total

    def account_summary(self, price_by_symbol: Mapping[str, Decimal] | None = None) -> AccountSummary:
        unrealized = self.unrealized_pnl(price_by_symbol)
        equity = self.balance + unrealized
        return AccountSummary(
            balance=self.balance,
            used_margin=sum((item.margin_used for item in self.open_positions), Decimal("0")),
            unrealized_pnl=unrealized,
            realized_pnl=self.realized_pnl,
            total_return_rate=(equity - self.initial_balance) / self.initial_balance,
            open_positions=len(self.open_positions),
            initial_balance=self.initial_balance,
        )

    def close_position(
        self,
        position_id: str,
        reference_candles: Sequence[Candle],
        fraction: Decimal = Decimal("1"),
        opposite_signal: ProfessionalSignal | None = None,
        reason: str = "manual",
        exchange_rtt_ms: float | None = None,
    ) -> TradeRecord:
        request_id = uuid.uuid4().hex
        started = time.perf_counter()
        position = self.positions.get(position_id)
        if position is None or position.status != "open":
            self._reject(request_id, "close", position_id, "position not found or closed", started)
        if exchange_rtt_ms is not None:
            self.rtt_ms.append(exchange_rtt_ms)
        if not Decimal("0") < fraction <= Decimal("1"):
            self._reject(request_id, "close", position.symbol, "fraction must be between 0 and 1", started)
        if opposite_signal is not None and opposite_signal.symbol == position.symbol and opposite_signal.direction != "hold" and opposite_signal.confidence >= 0.6:
            expected = "short" if position.side == "long" else "long"
            if opposite_signal.direction != expected:
                self._reject(request_id, "close", position.symbol, "closing signal conflicts with position", started)
        if not reference_candles or not reference_candles[-1].closed:
            self._reject(request_id, "close", position.symbol, "market data missing or unclosed", started)

        market_price = reference_candles[-1].close
        signed = Decimal("1") if position.side == "long" else Decimal("-1")
        return_pct = (market_price - position.entry_price) * signed / position.entry_price
        summary = self.account_summary()
        equity = summary.balance + summary.unrealized_pnl
        drawdown = (self.initial_balance - equity) / self.initial_balance
        if drawdown >= MAX_DRAWDOWN or return_pct <= -STOP_LOSS or return_pct >= PROFIT_TARGET:
            if return_pct >= PROFIT_TARGET and drawdown < MAX_DRAWDOWN and fraction < Decimal("1"):
                fraction = Decimal("0.5")
            else:
                fraction = Decimal("1")
            trade = self._fill_close(position, market_price, fraction, reason)
            self._event(request_id, "risk_close", position.symbol, True, reason, started)
            return trade

        return self._fill_close(position, market_price, fraction, reason)

    def _fill_close(self, position: PaperPosition, market_price: Decimal, fraction: Decimal, reason: str) -> TradeRecord:
        closing_quantity = (position.quantity * fraction).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        if closing_quantity <= 0 or closing_quantity > position.quantity:
            raise RiskRejectedError(
                "closing quantity invalid",
                RiskEvent(uuid.uuid4().hex, "close", position.symbol, False, "closing quantity invalid", 0),
            )
        if position.side == "long":
            exit_price = market_price * (Decimal("1") - SLIPPAGE_RATE)
        else:
            exit_price = market_price * (Decimal("1") + SLIPPAGE_RATE)
        signed = Decimal("1") if position.side == "long" else Decimal("-1")
        gross = (exit_price - position.entry_price) * closing_quantity * signed
        closing_notional = closing_quantity * exit_price
        fee = closing_notional * FEE_RATE
        slippage = closing_notional * SLIPPAGE_RATE
        net = gross - fee - slippage
        position.quantity -= closing_quantity
        position.notional -= closing_notional
        position.fees_paid += fee
        position.slippage_cost += slippage
        position.realized_pnl += net
        position.last_price = market_price
        self.balance += net
        self.realized_pnl += net
        trade = TradeRecord(
            position_id=position.position_id,
            symbol=position.symbol,
            side=position.side,
            entry_price=position.entry_price,
            exit_price=exit_price,
            quantity=closing_quantity,
            notional=closing_notional,
            gross_pnl=gross,
            fee=fee,
            slippage_cost=slippage,
            net_pnl=net,
        )
        self.trades.append(trade)
        if position.quantity <= Decimal("0.0000005"):
            position.status = "closed"
            position.quantity = Decimal("0")
        return trade

    def performance_stats(self) -> dict[str, float | None]:
        def percentile(values: list[float], ratio: float) -> float | None:
            if not values:
                return None
            ordered = sorted(values)
            return ordered[min(len(ordered) - 1, int(len(ordered) * ratio))]

        return {
            "decision_latency_avg_ms": round(sum(self.latencies_ms) / len(self.latencies_ms), 3) if self.latencies_ms else None,
            "decision_latency_p95_ms": percentile(self.latencies_ms, 0.95),
            "risk_latency_avg_ms": round(sum(item.latency_ms for item in self.risk_events) / len(self.risk_events), 3) if self.risk_events else None,
            "exchange_rtt_avg_ms": round(sum(self.rtt_ms) / len(self.rtt_ms), 3) if self.rtt_ms else None,
        }
