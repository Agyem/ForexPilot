from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.enums import Timeframe


@dataclass(frozen=True)
class Candle:
    symbol: str
    timeframe: Timeframe
    time_utc: datetime  # normalized UTC, start of candle
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    tick_volume: int
    spread: int
    real_volume: int = 0
    source: str = "unknown"
    retrieved_at_utc: datetime | None = None
    is_closed: bool = True

    @property
    def typical_price(self) -> Decimal:
        return (self.high + self.low + self.close) / Decimal("3")

    @property
    def body(self) -> Decimal:
        return abs(self.close - self.open)

    @property
    def range(self) -> Decimal:
        return self.high - self.low


class CandleSeries(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    symbol: str
    timeframe: Timeframe
    candles: list[Candle]
    source: str
    retrieved_at_utc: datetime
    expected_gap_minutes: int | None = None
    missing_periods: list[datetime] = Field(default_factory=list)
    duplicate_count: int = 0
    incomplete_excluded: int = 0


class PriceQuote(BaseModel):
    symbol: str
    bid: Decimal
    ask: Decimal
    spread_points: Decimal
    point: Decimal
    timestamp_utc: datetime
    stale: bool = False
    source: str
    retrieved_at_utc: datetime

    @field_validator("bid", "ask")
    @classmethod
    def non_negative(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("bid/ask must be positive")
        return v

    @property
    def mid(self) -> Decimal:
        return (self.bid + self.ask) / Decimal("2")


class AccountInfo(BaseModel):
    login: str
    server: str
    currency: str
    balance: Decimal
    equity: Decimal
    margin: Decimal
    free_margin: Decimal
    leverage: int
    is_demo: bool
    source: str
    retrieved_at_utc: datetime


class SymbolSpec(BaseModel):
    canonical: str
    broker_symbol: str
    digits: int
    point: Decimal
    contract_size: Decimal
    min_lot: Decimal
    max_lot: Decimal
    lot_step: Decimal
    tick_size: Decimal
    trade_mode: str
    swap_long: Decimal = Decimal("0")
    swap_short: Decimal = Decimal("0")
    commission_per_lot: Decimal = Decimal("0")
    currency_base: str = ""
    currency_profit: str = ""
    source: str


class MarketSnapshot(BaseModel):
    symbol: str
    quote: PriceQuote | None = None
    candles: dict[Timeframe, CandleSeries] = Field(default_factory=dict)
    error: str | None = None

    @property
    def is_usable(self) -> bool:
        return self.error is None and self.quote is not None and not self.quote.stale and bool(self.candles)
