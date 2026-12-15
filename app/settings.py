from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    environment: str = "development"
    live_trading_enabled: bool = False
    max_auto_notional_usd: float = 50.0
    max_auto_positions: int = 2
    max_auto_leverage: float = 3.0
    auto_trading_enabled: bool = True
    auto_scan_interval_seconds: int = 60
    daily_loss_limit_usd: float = 100.0
    kill_switch_enabled: bool = False
    symbol_whitelist: str = ""
    symbol_blacklist: str = ""
    live_auto_trading_enabled: bool = False
    rate_limit_per_minute: int = 120
    binance_base_url: str = "https://fapi.binance.com"
    llm_provider: str = "openai_compatible"
    llm_model: str = "gpt-4.1-mini"
    llm_api_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    paper_initial_balance: float = 10_000.0


settings = Settings()
