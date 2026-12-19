from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import Direction, MarketRegime, Timeframe, TradingSession
from app.services.strategies.base import StrategySignal


class MLResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    available: bool
    model_version: str = "untrained"
    feature_version: str = "v1"
    probability: Decimal | None = None
    direction: Direction = Direction.WAIT
    calibration_method: str | None = None
    drift_detected: bool = False
    reason: str = ""

    @property
    def usable(self) -> bool:
        return self.available and self.probability is not None and self.direction != Direction.WAIT


class AIAssessment(BaseModel):
    approved_direction: Direction = Direction.WAIT
    reasoning_summary: str = ""
    conflicting_signals: list[str] = Field(default_factory=list)
    market_risk: str = "UNKNOWN"
    invalidating_conditions: list[str] = Field(default_factory=list)
    failed: bool = False
    error: str | None = None


class Opportunity(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    symbol: str
    strategy_signal: StrategySignal
    regime: MarketRegime
    regime_confidence: Decimal
    session: TradingSession
    ml: MLResult
    ai: AIAssessment
    spread_points: Decimal
    quality_score: Decimal = Decimal("0")
    rank_score: Decimal = Decimal("0")
    rejected: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)
    evaluated_at_utc: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)
