from __future__ import annotations

import asyncio
import json
from typing import Any, Protocol

from pydantic import BaseModel, Field, field_validator

from app.core.config import Settings, get_settings
from app.core.enums import Direction
from app.core.logging import get_logger
from app.schemas.signals import AIAssessment

logger = get_logger(__name__)


class AIContext(BaseModel):
    """Strict, read-only context passed to AI. No credentials/balances/orders."""

    symbol: str
    regime: str
    session: str
    spread_points: str
    strategy_directions: list[str]
    ml_direction: str
    ml_probability: str | None = None
    indicators: dict[str, str] = Field(default_factory=dict)
    invalidating_conditions: list[str] = Field(default_factory=list)


class AIOutput(BaseModel):
    decision: Direction
    reasoning_summary: str
    conflicting_signals: list[str] = Field(default_factory=list)
    market_risk: str = "MEDIUM"
    invalidating_conditions: list[str] = Field(default_factory=list)

    @field_validator("reasoning_summary")
    @classmethod
    def non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("reasoning_summary must not be empty")
        return v[:600]

    @field_validator("market_risk")
    @classmethod
    def risk_allowed(cls, v: str) -> str:
        if v.upper() not in {"LOW", "MEDIUM", "HIGH", "UNKNOWN"}:
            raise ValueError("market_risk must be LOW/MEDIUM/HIGH/UNKNOWN")
        return v.upper()


class AIProvider(Protocol):
    def evaluate(self, context: AIContext) -> dict[str, Any]: ...


class StubAIProvider:
    """Conservative stub: never approves a trade without external validated AI."""

    def evaluate(self, context: AIContext) -> dict[str, Any]:
        return {
            "decision": "WAIT",
            "reasoning_summary": "AI provider not configured; conservative WAIT fallback.",
            "conflicting_signals": ["AI unavailable"],
            "market_risk": "UNKNOWN",
            "invalidating_conditions": list(context.invalidating_conditions),
        }


class AIEvaluator:
    """Validates AI output and degrades safely to WAIT on any failure."""

    def __init__(self, settings: Settings | None = None, provider: AIProvider | None = None):
        self.settings = settings or get_settings()
        self.provider = provider or StubAIProvider()

    def evaluate_sync(self, context: AIContext) -> AIAssessment:
        if not self.settings.ai_enabled:
            return AIAssessment(
                approved_direction=Direction.WAIT,
                reasoning_summary="AI disabled by configuration; safe WAIT.",
                market_risk="UNKNOWN",
            )
        try:
            raw = self.provider.evaluate(context)
            output = AIOutput.model_validate(raw)
            return AIAssessment(
                approved_direction=output.decision,
                reasoning_summary=output.reasoning_summary,
                conflicting_signals=output.conflicting_signals,
                market_risk=output.market_risk,
                invalidating_conditions=output.invalidating_conditions,
            )
        except Exception as exc:  # includes ValidationError, timeouts, provider errors
            logger.warning("AI evaluation failed; falling back to WAIT", extra={"error": str(exc)})
            return AIAssessment(
                approved_direction=Direction.WAIT,
                reasoning_summary="AI evaluation failed; safe WAIT fallback.",
                failed=True,
                error=str(exc),
                market_risk="HIGH",
            )

    async def evaluate(self, context: AIContext) -> AIAssessment:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.evaluate_sync, context),
                timeout=self.settings.ai_timeout_seconds,
            )
        except asyncio.TimeoutError:
            logger.warning("AI timeout; falling back to WAIT")
            return AIAssessment(
                approved_direction=Direction.WAIT,
                reasoning_summary="AI timeout; safe WAIT fallback.",
                failed=True,
                error="timeout",
                market_risk="HIGH",
            )

    @staticmethod
    def parse_json(text: str) -> dict[str, Any]:
        """Helper for JSON-string AI providers. Never interprets free-form text."""
        try:
            obj = json.loads(text)
            if not isinstance(obj, dict):
                raise ValueError("AI output must be a JSON object")
            return obj
        except Exception as exc:
            raise ValueError(f"invalid AI JSON: {exc}") from exc
