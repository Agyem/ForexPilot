from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "ForexPilot"
    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    log_level: str = "INFO"

    api_key: str = "change-me-local-api-key"
    admin_api_key: str = "change-me-admin-api-key"

    cors_allow_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "https://forexpilot-dashboard.onrender.com",
        ]
    )

    database_url: str = "sqlite+pysqlite:///./data/forexpilot.db"

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    trading_mode: Literal["PAPER", "RESEARCH"] = "PAPER"
    live_trading_enabled: bool = False
    broker_name: str = "MT5_DEMO"

    mt5_terminal_path: str = ""
    mt5_login: str = ""
    mt5_password: str = ""
    mt5_server: str = ""
    mt5_timeout_ms: int = 10000

    # NoDecode prevents pydantic-settings from JSON-decoding these env vars before our validators.
    symbols: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD", "USDCAD"]
    )
    timeframes: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["M15", "H1", "H4"])
    max_spread_points: Decimal = Decimal("30")
    stale_data_seconds: int = 300

    risk_per_trade: Decimal = Decimal("0.005")
    max_daily_loss: Decimal = Decimal("0.02")
    max_drawdown: Decimal = Decimal("0.10")
    max_open_positions: int = 3
    max_positions_per_symbol: int = 1
    max_correlated_positions: int = 2
    max_risk_per_currency: Decimal = Decimal("0.01")
    min_reward_to_risk: Decimal = Decimal("1.5")
    min_model_confidence: Decimal = Decimal("0.55")
    min_atr_points: Decimal = Decimal("5")

    paper_initial_balance: Decimal = Decimal("10000")
    paper_commission_per_lot: Decimal = Decimal("3.5")
    paper_slippage_points: Decimal = Decimal("1.0")

    telegram_bot_token: str = ""
    telegram_admin_chat_ids: str = ""
    telegram_enabled: bool = False

    ai_enabled: bool = False
    ai_timeout_seconds: int = 10
    ai_provider: str = "stub"
    ai_model: str = ""
    ai_api_key: str = ""

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, v: object) -> object:
        if isinstance(v, str):
            # Render exposes postgres://...; SQLAlchemy needs an explicit psycopg 3 driver.
            if v.startswith("postgres://"):
                return "postgresql+psycopg://" + v[len("postgres://") :]
            if v.startswith("postgresql://"):
                return "postgresql+psycopg://" + v[len("postgresql://") :]
        return v

    @field_validator("cors_allow_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: object) -> list[str]:
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        if isinstance(v, list):
            return [str(s).strip() for s in v if str(s).strip()]
        raise ValueError("cors_allow_origins must be a comma-separated string or list")

    @field_validator("symbols", mode="before")
    @classmethod
    def parse_symbols(cls, v: object) -> list[str]:
        if isinstance(v, str):
            items = [s.strip().upper() for s in v.split(",") if s.strip()]
            return items
        if isinstance(v, list):
            return [str(s).strip().upper() for s in v if str(s).strip()]
        raise ValueError("symbols must be a comma-separated string or list")

    @field_validator("timeframes", mode="before")
    @classmethod
    def parse_timeframes(cls, v: object) -> list[str]:
        allowed = {"M15", "H1", "H4"}
        if isinstance(v, str):
            items = [s.strip().upper() for s in v.split(",") if s.strip()]
        elif isinstance(v, list):
            items = [str(s).strip().upper() for s in v if str(s).strip()]
        else:
            raise ValueError("timeframes must be a comma-separated string or list")
        unknown = [t for t in items if t not in allowed]
        if unknown:
            raise ValueError(f"Unsupported timeframes: {unknown}. Allowed: {sorted(allowed)}")
        return items

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        up = v.upper()
        if up not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return up

    @model_validator(mode="after")
    def enforce_safety(self) -> "Settings":
        # Hard safety invariants for this project phase.
        if self.live_trading_enabled:
            raise ValueError("LIVE_TRADING_ENABLED must remain false in this build phase.")
        if self.trading_mode not in {"PAPER", "RESEARCH"}:
            raise ValueError("Only PAPER/RESEARCH modes are allowed.")
        if self.risk_per_trade <= 0 or self.risk_per_trade > Decimal("0.02"):
            raise ValueError("risk_per_trade must be > 0 and <= 0.02 (2%).")
        if self.max_daily_loss <= 0 or self.max_daily_loss > Decimal("0.1"):
            raise ValueError("max_daily_loss must be > 0 and <= 0.10 (10%).")
        if self.max_open_positions < 1:
            raise ValueError("max_open_positions must be >= 1")
        return self

    @property
    def telegram_admin_ids(self) -> set[int]:
        ids: set[int] = set()
        for part in self.telegram_admin_chat_ids.split(","):
            part = part.strip()
            if not part:
                continue
            ids.add(int(part))
        return ids

    @property
    def database_path(self) -> Path | None:
        prefix = "sqlite+pysqlite:///"
        if not self.database_url.startswith(prefix):
            return None
        raw = self.database_url[len(prefix) :]
        # Handle relative sqlite paths like ./data/forexpilot.db
        return Path(raw).resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
