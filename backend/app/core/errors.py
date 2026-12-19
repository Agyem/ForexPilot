from __future__ import annotations


class ForexPilotError(Exception):
    """Base error."""


class ConfigError(ForexPilotError):
    pass


class MarketDataError(ForexPilotError):
    pass


class MT5ConnectionError(MarketDataError):
    pass


class StaleDataError(MarketDataError):
    pass


class DataValidationError(MarketDataError):
    pass


class StrategyError(ForexPilotError):
    pass


class RiskError(ForexPilotError):
    pass


class RiskRejectedError(RiskError):
    def __init__(self, reason: str, details: dict | None = None):
        super().__init__(reason)
        self.reason = reason
        self.details = details or {}


class ExecutionError(ForexPilotError):
    pass


class LiveTradingDisabledError(ExecutionError):
    pass
