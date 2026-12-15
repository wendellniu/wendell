from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .analysis import MarketPrefilter
from .llm import LLMClient, LLMDecision
from .market_data import BinanceFuturesClient, MarketSnapshot
from .paper import PaperEngine
from .risk import AutoRiskController
from .settings import Settings


@dataclass(slots=True)
class AutoStatus:
    enabled: bool
    running: bool
    last_started_at: float | None = None
    last_completed_at: float | None = None
    progress: str = "idle"
    scanned_symbols: int = 0
    candidates: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    executions: list[dict[str, Any]] = field(default_factory=list)
    risk_rejections: list[dict[str, Any]] = field(default_factory=list)
    invalid_decisions: list[dict[str, Any]] = field(default_factory=list)
    last_error: str | None = None


class AutoTradingService:
    def __init__(
        self,
        settings: Settings,
        client: BinanceFuturesClient,
        prefilter: MarketPrefilter,
        llm: LLMClient,
        paper: PaperEngine,
        risk: AutoRiskController,
    ) -> None:
        self.settings = settings
        self.client = client
        self.prefilter = prefilter
        self.llm = llm
        self.paper = paper
        self.risk = risk
        self.status = AutoStatus(enabled=settings.auto_trading_enabled, running=False)
        self.decisions: list[dict[str, Any]] = []

    def snapshot_payload(self, snapshot: MarketSnapshot) -> dict[str, Any]:
        return {
            "symbol": snapshot.symbol,
            "last_price": snapshot.last_price,
            "quote_volume_24h": snapshot.quote_volume_24h,
            "price_change_percent": snapshot.price_change_percent,
            "funding_rate": snapshot.funding_rate,
            "open_interest": snapshot.open_interest,
            "momentum_5m": snapshot.momentum_5m,
            "momentum_15m": snapshot.momentum_15m,
            "momentum_1h": snapshot.momentum_1h,
            "volatility_15m": snapshot.volatility_15m,
            "trend_up": snapshot.trend_up,
            "depth_bid_usd": snapshot.depth_bid_usd,
            "depth_ask_usd": snapshot.depth_ask_usd,
            "depth_imbalance": snapshot.depth_imbalance,
            "anomaly": snapshot.anomaly,
            "anomaly_reasons": snapshot.anomaly_reasons,
        }

    async def scan_once(
        self,
        candidate_limit: int | None = None,
        decision_limit: int | None = None,
    ) -> dict[str, Any]:
        candidate_limit = candidate_limit or self.settings.candidate_pool_size
        decision_limit = decision_limit or min(3, self.settings.candidate_pool_size)
        started = time.time()
        status = self.status
        status.running = True
        status.last_started_at = started
        status.progress = "loading_universe"
        status.decisions = []
        status.executions = []
        status.risk_rejections = []
        status.invalid_decisions = []
        status.last_error = None
        scanned_symbols = await self.client.get_usdt_contracts()
        status.progress = "prefiltering"
        candidates = await self.prefilter.scan(limit=candidate_limit)
        status.scanned_symbols = len(scanned_symbols)
        status.candidates = [self.snapshot_payload(item) for item in candidates]
        status.progress = "llm_deciding"

        llm_configured = bool(self.llm.api_key)
        if not llm_configured:
            status.progress = "llm_not_configured"
        else:
            positions = self.paper.state.open_positions
            for snapshot in candidates[:decision_limit]:
                decision_id = f"auto-{uuid.uuid4().hex}"
                prompt = self._prompt(snapshot, positions)
                try:
                    decision = await self.llm.decide(prompt)
                except Exception as error:
                    rejected = {
                        "decision_id": decision_id,
                        "symbol": snapshot.symbol,
                        "error": str(error),
                        "provider": self.llm.provider,
                        "model": self.llm.model,
                    }
                    status.invalid_decisions.append(rejected)
                    self.decisions.insert(0, {"type": "invalid", "decision_id": decision_id, **rejected})
                    del self.decisions[200:]
                    continue

                self.decisions.insert(0, {"type": "decision", "decision_id": decision_id, **decision.model_dump()})
                del self.decisions[200:]
                status.decisions.append(decision.model_dump())
                risk = self.risk.evaluate(decision, decision_id)
                if not risk.accepted:
                    status.risk_rejections.append({
                        "decision_id": decision_id,
                        "symbol": decision.symbol,
                        "action": decision.action,
                        "reason": risk.reason,
                    })
                    continue
                candles = await self.client.get_klines(snapshot.symbol, "15m", 50)
                request = {**risk.request, "candles": candles}
                try:
                    result = self.paper.execute(self.paper_request(request))
                    execution = {
                        "decision_id": decision_id,
                        "symbol": decision.symbol,
                        "action": decision.action,
                        "accepted": True,
                        "position": result["position"].model_dump(),
                    }
                except ValueError as error:
                    execution = {
                        "decision_id": decision_id,
                        "symbol": decision.symbol,
                        "action": decision.action,
                        "accepted": False,
                        "reason": str(error),
                    }
                status.executions.append(execution)

        status.progress = "completed"
        status.last_completed_at = time.time()
        status.running = False
        return {
            "scanned_symbols": status.scanned_symbols,
            "candidates": status.candidates,
            "decisions": status.decisions,
            "rejected": status.invalid_decisions + status.risk_rejections,
            "executions": status.executions,
            "status": "invalid_llm_output" if status.invalid_decisions and not status.decisions else "ok",
            "message": None,
        }

    def paper_request(self, request: dict[str, Any]) -> Any:
        from .paper import PaperOrderRequest

        return PaperOrderRequest.model_validate(request)

    def _prompt(self, snapshot: MarketSnapshot, positions: list[dict[str, Any]]) -> str:
        return (
            f"{self.settings.llm_auto_prompt_template} "
            f"Hard rules: notional {self.settings.max_auto_notional_usd} USD, leverage {self.settings.max_auto_leverage}x, "
            f"max open positions {self.settings.max_auto_positions}. "
            f"Open positions: {[{'symbol': item['symbol'], 'side': item['side'], 'notional': item['notional']} for item in positions]}. "
            f"Candidate: {self.snapshot_payload(snapshot)}"
        )

    def start_background_task(self, app_state: Any) -> asyncio.Task[Any]:
        async def run() -> None:
            while True:
                try:
                    if self.status.enabled and self.llm.api_key:
                        await self.scan_once()
                    await asyncio.sleep(
                        self.settings.llm_decision_interval_seconds
                        if self.settings.auto_scan_enabled
                        else self.settings.auto_scan_interval_seconds
                    )
                except Exception as error:
                    self.status.last_error = str(error)
                    self.status.progress = "failed"
                    self.status.running = False
                    app_state.decisions.add({"type": "loop_error", "error": str(error)})
                    await asyncio.sleep(self.settings.auto_scan_interval_seconds)

        return asyncio.create_task(run())
