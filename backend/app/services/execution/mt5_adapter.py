from __future__ import annotations

from decimal import Decimal

from app.core.errors import LiveTradingDisabledError
from app.schemas.execution import ExecutionRequest, ExecutionResult

from .base import ExecutionBroker


class MT5ExecutionAdapter(ExecutionBroker):
    """Read-only MT5 execution adapter.

    Live order submission is intentionally disabled in this build phase.
    """

    def place_order(self, request: ExecutionRequest) -> ExecutionResult:
        raise LiveTradingDisabledError(
            "MT5 live order submission is disabled. Use PaperBroker only."
        )

    def get_balance(self) -> tuple[Decimal, Decimal]:
        raise LiveTradingDisabledError("MT5 execution adapter is read-only")
