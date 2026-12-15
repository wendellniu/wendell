from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .llm import LLMDecision
from .settings import Settings


@dataclass(slots=True)
class RiskDecision:
    accepted: bool
    reason: str | None
    request: dict[str, Any] | None = None


@dataclass(slots=True)
class RiskState:
    audit: list[dict[str, Any]] = field(default_factory=list)
    recent_rejections: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=100))
    consecutive_rejections: int = 0
    breaker_opened_at: float | None = None
    daily_date: str | None = None
    daily_start_pnl: float = 0.0


class AutoRiskController:
    def __init__(
        self,
        settings: Settings,
        paper_state: Any,
        requests_per_minute: int = 20,
        rejection_breaker_threshold: int = 10,
        rejection_cooldown_seconds: float = 30.0,
    ) -> None:
        self.settings = settings
        self.paper_state = paper_state
        self.requests_per_minute = requests_per_minute
        self.rejection_breaker_threshold = rejection_breaker_threshold
        self.rejection_cooldown_seconds = rejection_cooldown_seconds
        self.state = RiskState()
        self._requests: deque[float] = deque()

    def parse_symbols(self, value: str | list[str]) -> set[str]:
        if isinstance(value, list):
            return {item.strip().upper() for item in value if item.strip()}
        return {item.strip().upper() for item in value.split(",") if item.strip()}

    def breaker_open(self) -> bool:
        if self.state.breaker_opened_at is None:
            return False
        if time.monotonic() - self.state.breaker_opened_at >= self.rejection_cooldown_seconds:
            self.state.breaker_opened_at = None
            self.state.consecutive_rejections = 0
            return False
        return True

    def daily_pnl(self) -> float:
        unrealized = sum(
            (1 if item["side"] == "long" else -1)
            * float(item["quantity"])
            * (float(item["last_price"]) - float(item["entry_price"]))
            for item in self.paper_state.open_positions
        )
        current_pnl = float(self.paper_state.realized_pnl) + unrealized
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if self.state.daily_date != today:
            self.state.daily_date = today
            self.state.daily_start_pnl = current_pnl
        return current_pnl - self.state.daily_start_pnl

    def evaluate(self, decision: LLMDecision, decision_id: str) -> RiskDecision:
        audit = {
            "decision_id": decision_id,
            "decision": decision.model_dump(),
            "accepted": False,
            "reason": None,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        request: dict[str, Any] | None = None
        try:
            if self.settings.kill_switch_enabled:
                audit["reason"] = "kill switch enabled"
                return self._reject(audit, request)
            if self.breaker_open():
                audit["reason"] = "risk circuit breaker is open"
                return self._reject(audit, request)
            if self.daily_pnl() <= -self.settings.daily_loss_limit_usd:
                audit["reason"] = "daily loss limit reached"
                return self._reject(audit, request)

            whitelist = self.parse_symbols(self.settings.symbol_whitelist)
            blacklist = self.parse_symbols(self.settings.symbol_blacklist)
            if decision.symbol in blacklist:
                audit["reason"] = "symbol is blacklisted"
                return self._reject(audit, request)
            if whitelist and decision.symbol not in whitelist:
                audit["reason"] = "symbol is not whitelisted"
                return self._reject(audit, request)
            if decision.action == "hold":
                audit["reason"] = "hold decision"
                audit["accepted"] = True
                self.state.consecutive_rejections = 0
                self.state.audit.insert(0, audit)
                del self.state.audit[500:]
                return RiskDecision(False, audit["reason"])

            open_positions = self.paper_state.open_positions
            if decision.action in ("long", "short") and len(open_positions) >= self.settings.max_auto_positions:
                audit["reason"] = f"maximum of {self.settings.max_auto_positions} open positions reached"
                return self._reject(audit, request)
            if decision.action in ("close", "partial_close") and not any(item["symbol"] == decision.symbol for item in open_positions):
                audit["reason"] = "matching open position not found"
                return self._reject(audit, request)
            if decision.action in ("long", "short", "partial_close") and decision.notional_usd <= 0:
                audit["reason"] = "notional must be greater than zero"
                return self._reject(audit, request)
            if decision.action in ("long", "short", "partial_close") and decision.notional_usd > self.settings.max_auto_notional_usd:
                audit["reason"] = f"notional exceeds {self.settings.max_auto_notional_usd:.2f} USD cap"
                return self._reject(audit, request)
            if decision.leverage > self.settings.max_auto_leverage:
                audit["reason"] = f"leverage exceeds {self.settings.max_auto_leverage:g}x cap"
                return self._reject(audit, request)

            request = {
                "symbol": decision.symbol,
                "side": decision.action,
                "notional": 0 if decision.action == "close" else decision.notional_usd,
                "leverage": decision.leverage,
                "candles": [],
                "fraction": min(max(decision.notional_usd / max(self.settings.max_auto_notional_usd, 0.01), 0.01), 1.0) if decision.action == "partial_close" else 1.0,
                "request_id": decision_id,
            }
            audit["accepted"] = True
            self.state.consecutive_rejections = 0
            self.state.audit.insert(0, audit)
            del self.state.audit[500:]
            return RiskDecision(True, None, request)
        finally:
            if not audit["accepted"]:
                self.state.recent_rejections.appendleft(audit)
                while len(self.state.recent_rejections) > 100:
                    self.state.recent_rejections.pop()
                self.state.consecutive_rejections += 1
                if self.state.consecutive_rejections >= self.rejection_breaker_threshold:
                    self.state.breaker_opened_at = time.monotonic()

    def _reject(self, audit: dict[str, Any], request: dict[str, Any] | None) -> RiskDecision:
        self.state.audit.insert(0, audit)
        del self.state.audit[500:]
        return RiskDecision(False, audit["reason"], request)
