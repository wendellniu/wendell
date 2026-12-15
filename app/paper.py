from __future__ import annotations

import itertools
import json
import math
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError


class PaperOrderRequest(BaseModel):
    symbol: str
    side: Literal["long", "short", "close", "partial_close"]
    notional: float | str = Field(ge=0)
    leverage: float | str = Field(default=1, ge=1)
    candles: list[dict[str, Any]] = []
    fraction: float = Field(default=1.0, gt=0, le=1)
    request_id: str | None = None


class Position(BaseModel):
    position_id: str
    symbol: str
    side: str
    entry_price: str
    quantity: str
    notional: str
    leverage: str
    margin_used: str
    opened_at: str
    status: str
    realized_pnl: str
    fees_paid: str
    slippage_cost: str
    last_price: str


class RiskEvent(BaseModel):
    request_id: str
    action: str
    symbol: str
    accepted: bool
    reason: str | None
    latency_ms: int
    created_at: str


class AccountSummary(BaseModel):
    balance: str
    used_margin: str
    unrealized_pnl: str
    realized_pnl: str
    total_return_rate: str
    open_positions: int = 0
    initial_balance: str


@dataclass(slots=True)
class PaperState:
    balance: float = 10_000.0
    initial_balance: float = 10_000.0
    realized_pnl: float = 0.0
    positions: list[dict[str, Any]] = field(default_factory=list)
    risk_events: list[dict[str, Any]] = field(default_factory=list)
    audit_log: list[dict[str, Any]] = field(default_factory=list)
    request_hashes: dict[str, dict[str, Any]] = field(default_factory=dict)
    request_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    id_counter: itertools.count = field(default_factory=itertools.count)

    @property
    def used_margin(self) -> float:
        return sum(float(item["margin_used"]) for item in self.positions if item["status"] == "open")

    @property
    def open_positions(self) -> list[dict[str, Any]]:
        return [item for item in self.positions if item["status"] == "open"]


class PaperEngine:
    def __init__(self, initial_balance: float, max_notional: float, max_positions: int, max_leverage: float) -> None:
        self.state = PaperState(balance=initial_balance, initial_balance=initial_balance)
        self.max_notional = max_notional
        self.max_positions = max_positions
        self.max_leverage = max_leverage

    def configure(self, initial_balance: float, max_notional: float, max_positions: int, max_leverage: float) -> None:
        self.max_notional = max_notional
        self.max_positions = max_positions
        self.max_leverage = max_leverage

    def _event(self, request_id: str, action: str, symbol: str, accepted: bool, reason: str | None, started: float) -> dict[str, Any]:
        event = RiskEvent(
            request_id=request_id,
            action=action,
            symbol=symbol,
            accepted=accepted,
            reason=reason,
            latency_ms=int((time.time() - started) * 1000),
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        ).model_dump()
        self.state.risk_events.insert(0, event)
        del self.state.risk_events[200:]
        return event

    def _latest_price(self, request: PaperOrderRequest) -> float:
        for candle in reversed(request.candles):
            if candle.get("symbol") == request.symbol and candle.get("close"):
                return float(candle["close"])
        raise ValueError(f"no price supplied for {request.symbol}")

    def _hash_request(self, request: PaperOrderRequest) -> str:
        payload = request.model_dump(mode="json")
        payload["request_id"] = None
        return json.dumps(payload, sort_keys=True)

    def execute(self, request: PaperOrderRequest) -> dict[str, Any]:
        started = time.time()
        request_id = request.request_id or f"paper-{next(self.state.id_counter):08d}"
        request_hash = self._hash_request(request)
        audit = {"request_id": request_id, "request_hash": request_hash, "raw": request.model_dump(mode="json"), "accepted": False}
        self.state.audit_log.insert(0, audit)
        del self.state.audit_log[200:]
        if request.request_id and request.request_id in self.state.request_hashes:
            if self.state.request_hashes[request.request_id] != request_hash:
                event = self._event(request_id, request.side, request.symbol, False, "duplicate request id with different payload", started)
                raise ValueError(event["reason"])
            return self.state.request_results[request.request_id]
        notional = float(request.notional)
        leverage = float(request.leverage)
        price = self._latest_price(request)
        accepted = False
        reason: str | None = None
        try:
            if request.side in ("close", "partial_close"):
                open_position = next((item for item in self.state.open_positions if item["symbol"] == request.symbol), None)
                if not open_position:
                    reason = "matching open position not found"
                elif request.side == "partial_close" and notional > float(open_position["notional"]) + 0.01:
                    reason = "close notional exceeds position notional"
                else:
                    reason = None
                    accepted = True
            elif notional <= 0:
                reason = "notional must be greater than zero"
            elif notional > self.max_notional:
                reason = f"notional exceeds {self.max_notional:.2f} USD cap"
            elif leverage > self.max_leverage:
                reason = f"leverage exceeds {self.max_leverage:g}x cap"
            elif not math.isfinite(price) or price <= 0:
                reason = "invalid price"
            elif request.side in ("long", "short") and len(self.state.open_positions) >= self.max_positions:
                reason = f"maximum of {self.max_positions} open positions reached"
            else:
                open_position = next((item for item in self.state.open_positions if item["symbol"] == request.symbol), None)
                if open_position:
                    reason = "symbol already has an open position"
                elif request.side == "long" and self._long_bias_negative(request):
                    reason = "risk gate rejects long without positive short trend support"
                else:
                    reason = None
                    accepted = True
        finally:
            self._event(request_id, request.side, request.symbol, accepted, reason, started)
        if not accepted:
            raise ValueError(reason)
        if request.side in ("long", "short"):
            quantity = notional / price
            margin = notional / leverage
            fee = notional * 0.0004
            slippage = notional * 0.0002
            position = {
                "position_id": f"P{next(self.state.id_counter):08d}",
                "symbol": request.symbol,
                "side": request.side,
                "entry_price": f"{price:.8f}",
                "quantity": f"{quantity:.8f}",
                "notional": f"{notional:.2f}",
                "leverage": f"{leverage:.2f}",
                "margin_used": f"{margin:.2f}",
                "opened_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "status": "open",
                "realized_pnl": "0.00000000",
                "fees_paid": f"{fee:.8f}",
                "slippage_cost": f"{slippage:.8f}",
                "last_price": f"{price:.8f}",
            }
            self.state.positions.append(position)
            self.state.balance -= fee + slippage
            result = {"signal": {"symbol": request.symbol, "side": request.side, "accepted": True}, "position": Position(**position)}
        else:
            position = next(item for item in self.state.open_positions if item["symbol"] == request.symbol)
            close_notional = notional if request.fraction < 1 else float(position["notional"])
            quantity = close_notional / price
            entry_quantity = float(position["quantity"])
            remaining_quantity = max(entry_quantity - quantity, 0.0)
            entry_price = float(position["entry_price"])
            direction = 1 if position["side"] == "long" else -1
            gross_pnl = direction * quantity * (price - entry_price)
            fee = close_notional * 0.0004
            slippage = close_notional * 0.0002
            net_pnl = gross_pnl - fee - slippage
            self.state.realized_pnl += net_pnl
            self.state.balance += net_pnl
            position["last_price"] = f"{price:.8f}"
            position["notional"] = f"{remaining_quantity * price:.2f}"
            position["quantity"] = f"{remaining_quantity:.8f}"
            position["realized_pnl"] = f"{float(position['realized_pnl']) + net_pnl:.8f}"
            position["fees_paid"] = f"{float(position['fees_paid']) + fee:.8f}"
            position["slippage_cost"] = f"{float(position['slippage_cost']) + slippage:.8f}"
            position["status"] = "closed" if remaining_quantity == 0 else "open"
            if position["status"] == "closed":
                self.state.positions.remove(position)
                position_copy = dict(position)
                position_copy["status"] = "closed"
                self.state.positions.append(position_copy)
            result = {"signal": {"symbol": request.symbol, "side": request.side, "accepted": True}, "position": Position(**position)}
        self.state.request_hashes[request_id] = request_hash
        self.state.request_results[request_id] = result
        audit.update({"accepted": True, "result": "executed"})
        return result

    def _long_bias_negative(self, request: PaperOrderRequest) -> bool:
        closes = [float(item["close"]) for item in request.candles if item.get("symbol") == request.symbol]
        if len(closes) < 3:
            return True
        return closes[-1] <= closes[-3]

    def _unrealized_pnl(self) -> float:
        return sum(
            (1 if item["side"] == "long" else -1)
            * float(item["quantity"])
            * (float(item["last_price"]) - float(item["entry_price"]))
            for item in self.state.open_positions
        )

    def summary(self) -> AccountSummary:
        return AccountSummary(
            balance=f"{self.state.balance:.8f}",
            used_margin=f"{self.state.used_margin:.8f}",
            unrealized_pnl=f"{self._unrealized_pnl():.8f}",
            realized_pnl=f"{self.state.realized_pnl:.8f}",
            total_return_rate=f"{self.state.realized_pnl / self.state.initial_balance:.8f}",
            open_positions=len(self.state.open_positions),
            initial_balance=f"{self.state.initial_balance:.8f}",
        )
