from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ExecutionMode = Literal["paper", "live"]
BackoffStrategy = Literal["exponential", "fixed", "linear"]
LLMProvider = Literal["openai", "anthropic", "azure_openai", "openai_compatible"]
ResponseParseStrategy = Literal["json_extract", "strict_json", "reasoning_content"]

ALLOWED_INTERVALS = {"1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "1d"}


def _list_from_text(value: str | list[str]) -> list[str]:
    if isinstance(value, list):
        return value
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", validate_assignment=True)

    environment: str = "development"
    main_backend_api_base_url: str = "/api/v1"
    paper_backend_api_base_url: str = "/paper/api/v1"
    exchange_adapter: Literal["binance_futures"] = "binance_futures"
    trading_environment: Literal["mainnet", "testnet"] = "mainnet"
    binance_base_url: str = "https://fapi.binance.com"
    service_refresh_interval_ms: int = Field(default=5000, ge=500, le=300_000)
    candle_default_interval: str = "1m"
    candle_limit: int = Field(default=180, ge=10, le=500)
    default_symbol: str = "BTCUSDT"
    symbols: list[str] = Field(default_factory=lambda: ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"])
    intervals: list[str] = Field(default_factory=lambda: ["1m", "5m", "15m", "1h", "4h", "1d"])
    rate_limit_per_minute: int = Field(default=120, ge=1, le=2400)
    request_coalescing_enabled: bool = True
    backoff_strategy: BackoffStrategy = "exponential"
    base_backoff_ms: int = Field(default=500, ge=100, le=60_000)
    max_backoff_ms: int = Field(default=10_000, ge=500, le=300_000)

    execution_mode: ExecutionMode = "paper"
    live_trading_enabled: bool = False
    live_auto_trading_enabled: bool = False
    auto_trading_enabled: bool = False
    auto_scan_enabled: bool = True
    full_market_scan_enabled: bool = True
    candidate_pool_size: int = Field(default=20, ge=1, le=200)
    auto_scan_interval_seconds: int = Field(default=60, ge=10, le=86_400)
    llm_decision_interval_seconds: int = Field(default=15, ge=5, le=86_400)
    max_auto_notional_usd: float = Field(default=50.0, gt=0, le=10_000)
    max_auto_positions: int = Field(default=2, ge=1, le=20)
    max_auto_leverage: float = Field(default=3.0, ge=1, le=25)
    stop_loss_percent: float = Field(default=1.5, gt=0, le=50)
    take_profit_percent: float = Field(default=3.0, gt=0, le=100)
    partial_close_percent: float = Field(default=50, gt=0, le=100)
    daily_loss_limit_usd: float = Field(default=100.0, gt=0, le=1_000_000)
    min_liquidation_distance_percent: float = Field(default=3.0, gt=0, le=100)
    symbol_whitelist: list[str] = Field(default_factory=list)
    symbol_blacklist: list[str] = Field(default_factory=list)
    kill_switch_enabled: bool = False
    paper_initial_balance: float = Field(default=10_000.0, gt=0, le=10_000_000)

    binance_api_key_status: Literal["unconfigured", "configured"] = "unconfigured"
    binance_credentials_updated_at: str | None = None
    llm_provider: LLMProvider = "openai_compatible"
    llm_model: str = "gpt-4.1-mini"
    llm_api_base_url: str = "https://api.openai.com/v1"
    llm_enabled: bool = True
    llm_timeout_ms: int = Field(default=30_000, ge=1000, le=120_000)
    llm_temperature: float = Field(default=0.2, ge=0, le=2)
    llm_max_tokens: int = Field(default=1024, ge=1, le=128_000)
    llm_reasoning_max_tokens: int = Field(default=2048, ge=1, le=128_000)
    llm_response_parse_strategy: ResponseParseStrategy = "json_extract"
    llm_auto_prompt_template: str = (
        "You are a cautious Binance Futures trading decision engine. Return only one JSON object. "
        "Allowed actions: long, short, close, partial_close, hold. Prefer hold unless multiple factors align."
    )
    llm_api_key_status: Literal["unconfigured", "configured"] = "unconfigured"
    llm_credentials_updated_at: str | None = None

    @field_validator("symbols", "intervals", "symbol_whitelist", "symbol_blacklist", mode="before")
    @classmethod
    def split_list(cls, value: str | list[str]) -> list[str]:
        return _list_from_text(value)

    @field_validator("symbols", "symbol_whitelist", "symbol_blacklist")
    @classmethod
    def upper_symbols(cls, value: list[str]) -> list[str]:
        cleaned = []
        for item in value:
            symbol = item.strip().upper()
            if not symbol.isalnum():
                raise ValueError(f"invalid symbol: {symbol}")
            cleaned.append(symbol)
        return cleaned

    @field_validator("intervals")
    @classmethod
    def validate_intervals(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("intervals cannot be empty")
        for item in value:
            if item not in ALLOWED_INTERVALS:
                raise ValueError(f"unsupported interval: {item}")
        return value

    @field_validator("main_backend_api_base_url", "paper_backend_api_base_url", "binance_base_url", "llm_api_base_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        if value.startswith("/"):
            return value.rstrip("/") or "/"
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an http(s) URL or a relative API path")
        return value.rstrip("/")

    @model_validator(mode="after")
    def validate_defaults(self) -> "Settings":
        object.__setattr__(self, "symbols", self.symbols or ["BTCUSDT"])
        if self.default_symbol.upper() not in self.symbols:
            raise ValueError("default_symbol must be included in symbols")
        if self.candle_default_interval not in self.intervals:
            raise ValueError("candle_default_interval must be included in intervals")
        if self.max_backoff_ms < self.base_backoff_ms:
            raise ValueError("max_backoff_ms must be greater than or equal to base_backoff_ms")
        if self.execution_mode == "live" and not self.live_trading_enabled:
            raise ValueError("live execution requires live_trading_enabled")
        if self.live_auto_trading_enabled and not self.live_trading_enabled:
            raise ValueError("live auto trading requires live_trading_enabled")
        return self


settings = Settings()
