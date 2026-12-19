from __future__ import annotations

from enum import StrEnum


class Timeframe(StrEnum):
    M15 = "M15"
    H1 = "H1"
    H4 = "H4"


class Direction(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    WAIT = "WAIT"


class MarketRegime(StrEnum):
    BULLISH_TREND = "BULLISH_TREND"
    BEARISH_TREND = "BEARISH_TREND"
    SIDEWAYS = "SIDEWAYS"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    LOW_VOLATILITY = "LOW_VOLATILITY"
    UNCERTAIN = "UNCERTAIN"


class TradingSession(StrEnum):
    ASIA = "ASIA"
    LONDON = "LONDON"
    NEW_YORK = "NEW_YORK"
    LONDON_NEW_YORK_OVERLAP = "LONDON_NEW_YORK_OVERLAP"
    OFF_HOURS = "OFF_HOURS"


class DecisionStatus(StrEnum):
    COLLECTED = "COLLECTED"
    ANALYZED = "ANALYZED"
    RANKED = "RANKED"
    RISK_REJECTED = "RISK_REJECTED"
    APPROVED = "APPROVED"
    EXECUTED_PAPER = "EXECUTED_PAPER"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    SKIPPED = "SKIPPED"


class OrderStatus(StrEnum):
    PENDING = "PENDING"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class PositionStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class BotState(StrEnum):
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    EMERGENCY_STOPPED = "EMERGENCY_STOPPED"
    DAILY_LOCKED = "DAILY_LOCKED"
