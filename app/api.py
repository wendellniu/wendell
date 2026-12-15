import time
import base64
import json
from datetime import datetime, timezone
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pydantic import ValidationError

from .analysis import MarketPrefilter
from .config_store import RuntimeConfigStore
from .llm import LLMClient, DecisionJournal
from .market_data import BinanceFuturesClient, RateLimiter, MarketSnapshot
from .paper import PaperEngine, PaperOrderRequest
from .risk import AutoRiskController
from .settings import settings
from .trading import AutoTradingService


class HealthResponse(BaseModel):
    status: str
    environment: str


def validation_detail(error: ValidationError) -> list[dict[str, Any]]:
    return error.errors(include_url=False, include_input=False, include_context=False)


class ScanResponse(BaseModel):
    scanned_symbols: int
    candidates: list[dict[str, Any]]
    decisions: list[dict[str, Any]]
    rejected: list[dict[str, Any]]
    executions: list[dict[str, Any]] = []
    status: str
    message: str | None = None


def create_paper_engine() -> PaperEngine:
    return PaperEngine(
        settings.paper_initial_balance,
        settings.max_auto_notional_usd,
        settings.max_auto_positions,
        settings.max_auto_leverage,
    )


class AppState:
    def __init__(self) -> None:
        self.config_store = RuntimeConfigStore()
        self.config_store.apply(settings)
        settings.binance_api_key_status = "configured" if self.config_store.has_secret("binance_credentials") else "unconfigured"
        settings.llm_api_key_status = "configured" if self.config_store.has_secret("llm_api_key") else "unconfigured"
        self.rate_limiter = RateLimiter(settings.rate_limit_per_minute)
        self.client = BinanceFuturesClient(settings.binance_base_url, self.rate_limiter)
        self.prefilter = MarketPrefilter(self.client)
        self.llm = LLMClient(
            settings.llm_provider,
            settings.llm_model,
            settings.llm_api_base_url,
            self.config_store.secret("llm_api_key"),
            settings.llm_timeout_ms,
            settings.llm_temperature,
            settings.llm_max_tokens,
            settings.llm_reasoning_max_tokens,
            settings.llm_response_parse_strategy,
        )
        self.decisions = DecisionJournal()
        self.paper = create_paper_engine()
        self.risk = AutoRiskController(settings, self.paper.state)
        self.auto = AutoTradingService(settings, self.client, self.prefilter, self.llm, self.paper, self.risk)
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.public_key = self.private_key.public_key()
        self.last_scan: ScanResponse | None = None
        self.llm_configured = bool(self.llm.api_key)
        self.llm_provider = settings.llm_provider
        self.llm_model = settings.llm_model
        self.llm_api_base_url = settings.llm_api_base_url
        self.llm_enabled = True
        self.llm_api_key = self.llm.api_key
        self.encrypted_credentials: bytes | None = None
        self.credentials_configured = bool(self.config_store.secret("binance_credentials"))
        self.background_task = None

    @property
    def public_pem(self) -> str:
        return self.public_key.public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()

    def decrypt_payload(self, ciphertext: str, required_fields: list[str] | None = None) -> dict[str, Any]:
        decrypted = self.private_key.decrypt(
            base64.b64decode(ciphertext),
            padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
        )
        payload = json.loads(decrypted.decode())
        if required_fields and not all(payload.get(field_name) for field_name in required_fields):
            raise ValueError("missing required secret fields")
        return payload

    def sync_runtime_config(self) -> None:
        self.rate_limiter.configure(settings.rate_limit_per_minute)
        self.client.configure(
            settings.binance_base_url,
            settings.rate_limit_per_minute,
            settings.request_coalescing_enabled,
            settings.backoff_strategy,
            settings.base_backoff_ms,
            settings.max_backoff_ms,
        )
        self.llm = LLMClient(
            settings.llm_provider,
            settings.llm_model,
            settings.llm_api_base_url,
            self.config_store.secret("llm_api_key"),
            settings.llm_timeout_ms,
            settings.llm_temperature,
            settings.llm_max_tokens,
            settings.llm_reasoning_max_tokens,
            settings.llm_response_parse_strategy,
        )
        self.auto.llm = self.llm
        self.paper.configure(
            settings.paper_initial_balance,
            settings.max_auto_notional_usd,
            settings.max_auto_positions,
            settings.max_auto_leverage,
        )
        self.auto.status.enabled = settings.auto_trading_enabled
        self.llm_configured = bool(self.llm.api_key)
        self.llm_provider = settings.llm_provider
        self.llm_model = settings.llm_model
        self.llm_api_base_url = settings.llm_api_base_url
        self.llm_enabled = settings.llm_enabled
        self.llm_api_key = self.llm.api_key
        self.credentials_configured = bool(self.config_store.secret("binance_credentials"))


state: AppState | None = None


def get_state() -> AppState:
    global state
    if state is None:
        state = AppState()
    return state


api_router = APIRouter(prefix="/api/v1")
paper_router = APIRouter()


@api_router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", environment=settings.environment)


@api_router.get("/market/candles")
async def candles(
    symbol: str,
    interval: str = "15m",
    limit: int = 180,
    current: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    if symbol.upper().endswith("USDT") and symbol.upper().endswith("USDT"):
        pass
    try:
        contracts = await current.client.get_usdt_contracts()
        if symbol.upper() not in {item.symbol for item in contracts}:
            raise HTTPException(status_code=404, detail="symbol is not an active Binance USDT futures contract")
        return await current.client.get_klines(symbol.upper(), interval, min(max(limit, 1), 500))
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@api_router.get("/futures/universe")
async def universe(current: AppState = Depends(get_state)) -> dict[str, Any]:
    contracts = await current.client.get_usdt_contracts()
    return {"count": len(contracts), "symbols": [item.symbol for item in contracts]}


@api_router.post("/auto/scan", response_model=ScanResponse)
async def auto_scan(
    candidate_limit: int = 20,
    decision_limit: int = 3,
    current: AppState = Depends(get_state),
) -> ScanResponse:
    try:
        result = await current.auto.scan_once(candidate_limit, decision_limit)
        response = ScanResponse(
            scanned_symbols=result["scanned_symbols"],
            candidates=result["candidates"],
            decisions=result["decisions"],
            rejected=result["rejected"],
            executions=result["executions"],
            status=result["status"],
            message=result["message"],
        )
        current.last_scan = response
        return response
    except Exception as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@api_router.get("/auto/scan/last", response_model=ScanResponse)
async def last_scan(current: AppState = Depends(get_state)) -> ScanResponse:
    if current.last_scan is None:
        raise HTTPException(status_code=404, detail="no scan has run yet")
    return current.last_scan


@api_router.get("/auto/status")
async def auto_status(current: AppState = Depends(get_state)) -> dict[str, Any]:
    status = current.auto.status
    return {
        "enabled": status.enabled,
        "running": status.running,
        "progress": status.progress,
        "last_started_at": status.last_started_at,
        "last_completed_at": status.last_completed_at,
        "scanned_symbols": status.scanned_symbols,
        "candidate_count": len(status.candidates),
        "decision_count": len(status.decisions),
        "execution_count": len(status.executions),
        "risk_rejection_count": len(status.risk_rejections),
        "invalid_decision_count": len(status.invalid_decisions),
        "last_error": status.last_error,
        "paper_trading": True,
        "live_trading_enabled": settings.live_trading_enabled,
        "live_auto_trading_enabled": settings.live_auto_trading_enabled,
        "kill_switch_enabled": settings.kill_switch_enabled,
        "daily_loss_limit_usd": settings.daily_loss_limit_usd,
    }


@api_router.get("/auto/decisions")
async def decisions(limit: int = 50, current: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return current.decisions.list(limit)


@api_router.get("/auto/execution-log")
async def auto_execution_log(limit: int = 100, current: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return current.auto.status.executions[:limit]


@api_router.get("/auto/risk-audit")
async def auto_risk_audit(limit: int = 100, current: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return current.risk.state.audit[:limit]


@api_router.get("/config")
async def read_config(current: AppState = Depends(get_state)) -> dict[str, Any]:
    current.config_store.reload()
    current.config_store.apply(settings)
    current.sync_runtime_config()
    payload = settings.model_dump()
    payload.update({
        "persisted": True,
        "binance_api_key_masked": "••••" if current.credentials_configured else None,
        "llm_api_key_masked": "••••" if current.llm_configured else None,
    })
    return payload


class RuntimeConfigRequest(BaseModel):
    encrypted_binance_credentials: str | None = None
    encrypted_llm_api_key: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)


@api_router.post("/config")
async def update_config(body: RuntimeConfigRequest, current: AppState = Depends(get_state)) -> dict[str, Any]:
    values = dict(body.values)
    values.pop("encrypted_binance_credentials", None)
    values.pop("encrypted_llm_api_key", None)
    current.config_store.reload()
    current.config_store.apply(settings)
    try:
        audit_entry = current.config_store.save(settings, values)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=validation_detail(error)) from error

    try:
        if body.encrypted_binance_credentials:
            payload = current.decrypt_payload(body.encrypted_binance_credentials, ["api_key", "api_secret"])
            current.config_store.set_secret("binance_credentials", json.dumps(payload))
            settings.binance_api_key_status = "configured"
            settings.binance_credentials_updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        if body.encrypted_llm_api_key:
            payload = current.decrypt_payload(body.encrypted_llm_api_key, ["api_key"])
            current.config_store.set_secret("llm_api_key", payload["api_key"])
            settings.llm_api_key_status = "configured"
            settings.llm_credentials_updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        current.config_store._write_atomic()
        current.sync_runtime_config()
    except Exception as error:
        raise HTTPException(status_code=400, detail="encrypted secret could not be stored") from error
    return await read_config(current)


@api_router.get("/config/audit")
async def config_audit(limit: int = 100, current: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return current.config_store.audit_log(min(max(limit, 1), 200))


@api_router.get("/llm/public-key")
async def llm_public_key(current: AppState = Depends(get_state)) -> dict[str, str]:
    return {"key_id": "runtime-ephemeral", "public_key": current.public_pem}


@api_router.get("/llm/providers")
async def llm_providers() -> list[dict[str, str]]:
    return [
        {"id": "openai", "label": "OpenAI", "default_model": "gpt-4.1-mini", "default_api_base_url": "https://api.openai.com/v1"},
        {"id": "anthropic", "label": "Anthropic", "default_model": "claude-sonnet-4-5", "default_api_base_url": "https://api.anthropic.com"},
        {"id": "openai_compatible", "label": "OpenAI Compatible", "default_model": "gpt-4.1-mini", "default_api_base_url": "https://provider.example.com/v1"},
    ]


@api_router.get("/llm/config")
async def llm_config(current: AppState = Depends(get_state)) -> dict[str, Any]:
    return {
        "configured": bool(current.llm_api_key),
        "provider": current.llm_provider,
        "model": current.llm_model,
        "api_base_url": current.llm_api_base_url,
        "enabled": current.llm_enabled,
        "key_id": "runtime-ephemeral" if current.llm_api_key else None,
        "updated_at": None,
    }


class LLMConfigRequest(BaseModel):
    provider: str
    model: str
    api_base_url: str
    enabled: bool = True
    encrypted_api_key: str | None = None


@api_router.post("/llm/config")
async def save_llm_config(body: LLMConfigRequest, current: AppState = Depends(get_state)) -> dict[str, Any]:
    values = {
        "llm_provider": body.provider,
        "llm_model": body.model,
        "llm_api_base_url": body.api_base_url,
        "llm_enabled": body.enabled,
    }
    try:
        current.config_store.save(settings, values)
        if body.encrypted_api_key:
            payload = current.decrypt_payload(body.encrypted_api_key, ["api_key"])
            current.config_store.set_secret("llm_api_key", payload["api_key"])
            settings.llm_api_key_status = "configured"
            settings.llm_credentials_updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            current.config_store._write_atomic()
        current.sync_runtime_config()
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=validation_detail(error)) from error
    except Exception as error:
        if isinstance(error, HTTPException):
            raise
        raise HTTPException(status_code=400, detail="encrypted API key could not be decrypted") from error
    return await llm_config(current)


@api_router.delete("/llm/config")
async def clear_llm_config(current: AppState = Depends(get_state)) -> dict[str, bool]:
    current.config_store.set_secret("llm_api_key", "")
    current.config_store._write_atomic()
    current.config_store.save(settings, {"llm_enabled": False})
    settings.llm_api_key_status = "unconfigured"
    current.sync_runtime_config()
    return {"cleared": True}


class LLMChatRequest(BaseModel):
    messages: list[dict[str, str]]
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=1024, ge=1, le=128_000)
    timeout_ms: int = Field(default=30_000, ge=1_000, le=120_000)


@api_router.post("/llm/chat/completions")
async def llm_chat(body: LLMChatRequest, current: AppState = Depends(get_state)) -> dict[str, Any]:
    if not current.llm_api_key or not current.llm_enabled:
        raise HTTPException(status_code=409, detail="LLM provider is not configured or enabled")
    try:
        prompt = "\n\n".join(f"{item['role']}: {item['content']}" for item in body.messages)
        started = time.perf_counter()
        client = current.llm
        content = await client.complete(prompt, timeout=body.timeout_ms / 1000)
        return {
            "id": f"chat-{int(time.time())}",
            "provider": current.llm_provider,
            "model": current.llm_model,
            "messages": body.messages,
            "content": content,
            "finish_reason": "stop",
            "usage": {},
            "status": "success",
            "error": None,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"LLM request failed: {error}") from error


@api_router.get("/strategies")
async def strategies() -> list[dict[str, Any]]:
    return [
        {"id": "llm-market-scan", "name": "LLM Futures Scanner", "status": "configured" if state and state.llm_configured else "unconfigured", "symbol": "ALL_USDT", "parameters": {"max_notional": settings.max_auto_notional_usd, "max_positions": settings.max_auto_positions}},
        {"id": "trend-guard", "name": "Trend Guard", "status": "active", "symbol": "ALL_USDT", "parameters": {"lookback": 3}},
    ]


class CredentialStatusResponse(BaseModel):
    configured: bool
    persisted: bool
    key_id: str | None
    updated_at: str | None


@api_router.get("/credentials/status", response_model=CredentialStatusResponse)
async def credential_status(current: AppState = Depends(get_state)) -> CredentialStatusResponse:
    return CredentialStatusResponse(
        configured=current.credentials_configured,
        persisted=current.credentials_configured,
        key_id="encrypted-file" if current.credentials_configured else None,
        updated_at=settings.binance_credentials_updated_at,
    )


@api_router.get("/credentials/public-key")
async def credential_public_key(current: AppState = Depends(get_state)) -> dict[str, str]:
    return {"key_id": "runtime-ephemeral", "public_key": current.public_pem}


class CredentialSubmission(BaseModel):
    ciphertext: str


@api_router.post("/credentials", response_model=CredentialStatusResponse)
async def save_credentials(body: CredentialSubmission, current: AppState = Depends(get_state)) -> CredentialStatusResponse:
    try:
        payload = current.decrypt_payload(body.ciphertext, ["api_key", "api_secret"])
        current.config_store.set_secret("binance_credentials", json.dumps(payload))
        current.config_store._write_atomic()
        settings.binance_api_key_status = "configured"
        settings.binance_credentials_updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        current.credentials_configured = True
    except Exception as error:
        raise HTTPException(status_code=400, detail="credentials could not be decrypted") from error
    return await credential_status(current)


@api_router.get("/strategies/{strategy_id}/signals")
async def strategy_signals(strategy_id: str, limit: int = 50, current: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    if strategy_id != "llm-market-scan":
        return []
    signals = []
    for item in current.decisions.list(min(limit, 100)):
        if item.get("type") != "decision":
            continue
        action = item.get("action")
        signals.append({
            "strategy_id": "llm-market-scan",
            "symbol": item.get("symbol"),
            "side": {"long": "buy", "short": "sell", "close": "flat", "partial_close": "reduce", "hold": "hold"}.get(action, "unknown"),
            "action": action,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(item.get("created_at", time.time()))),
            "reason": item.get("reason", ""),
        })
    return signals


@api_router.get("/risk/events")
async def global_risk_events(current: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return current.paper.state.risk_events


@api_router.get("/orders/{exchange}")
async def orders(exchange: str, symbol: str | None = None) -> list[dict[str, Any]]:
    if exchange != "binance":
        raise HTTPException(status_code=404, detail="unsupported exchange")
    return []


@api_router.get("/live/account/summary")
async def live_account_summary() -> dict[str, Any]:
    reason = "Live 自动交易未启用" if settings.live_auto_trading_enabled else "Live 手动交易未启用"
    return {
        "configured": False,
        "reason": reason,
        "wallet_balance": "0.00000000",
        "unrealized_pnl": "0.00000000",
        "margin_balance": "0.00000000",
        "available_balance": "0.00000000",
        "initial_margin": "0.00000000",
        "maintenance_margin": "0.00000000",
        "unrealized_return_rate": "0.00000000",
    }


@api_router.post("/orders")
async def submit_manual_order(body: dict[str, Any]) -> dict[str, Any]:
    if not settings.live_trading_enabled:
        return {
            "order_id": "paper-disabled",
            "client_order_id": "paper-disabled",
            "status": "REJECTED",
            "filled_quantity": "0",
            "average_fill_price": None,
            "reason": "live trading is disabled; use Paper mode",
        }
    raise HTTPException(status_code=503, detail="live execution requires verified credentials and explicit enablement")


@paper_router.get("/health", response_model=HealthResponse)
async def paper_health() -> HealthResponse:
    return HealthResponse(status="ok", environment=f"{settings.environment}:paper")


@paper_router.get("/account/summary")
async def account_summary(current: AppState = Depends(get_state)) -> dict[str, Any]:
    return current.paper.summary().model_dump()


@paper_router.get("/auto/positions")
async def paper_positions(current: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return [Position(**item).model_dump() for item in current.paper.state.positions if item["status"] == "open"]


@paper_router.get("/risk/events")
async def paper_risk_events(current: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    return current.paper.state.risk_events


@paper_router.post("/auto/orders")
async def paper_order(body: dict[str, Any], current: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        request = PaperOrderRequest.model_validate(body)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=error.errors(include_url=False)) from error
    try:
        result = current.paper.execute(request)
    except ValueError as error:
        raise HTTPException(status_code=403, detail={"reason": str(error)}) from error
    return {"signal": result["signal"], "position": result["position"].model_dump()}
