from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.enums import Direction, Timeframe
from app.services.intelligence.registry import IndicatorSet


class StrategySignal(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    symbol: str
    direction: Direction
    strategy_id: str
    timeframe: Timeframe
    entry_reference: Decimal
    stop_loss_reference: Decimal
    take_profit_reference: Decimal
    reward_to_risk: Decimal
    supporting_indicators: dict[Timeframe, IndicatorSet]
    invalidating_conditions: list[str] = Field(default_factory=list)
    quality_score: Decimal = Decimal("0.5")
    timestamp_utc: datetime
    expires_at_utc: datetime

    @model_validator(mode="after")
    def validate_levels(self) -> "StrategySignal":
        if self.direction == Direction.WAIT:
            return self
        if self.direction == Direction.BUY:
            if not self.stop_loss_reference < self.entry_reference < self.take_profit_reference:
                raise ValueError("BUY requires SL < entry < TP")
            risk = self.entry_reference - self.stop_loss_reference
            reward = self.take_profit_reference - self.entry_reference
        else:
            if not self.take_profit_reference < self.entry_reference < self.stop_loss_reference:
                raise ValueError("SELL requires TP < entry < SL")
            risk = self.stop_loss_reference - self.entry_reference
            reward = self.entry_reference - self.take_profit_reference
        if risk <= 0:
            raise ValueError("risk must be positive")
        expected = reward / risk
        if abs(expected - self.reward_to_risk) > Decimal("0.02"):
            raise ValueError(f"reward_to_risk {self.reward_to_risk} does not match levels ({expected})")
        if self.expires_at_utc <= self.timestamp_utc:
            raise ValueError("expiration must be after timestamp")
        return self
