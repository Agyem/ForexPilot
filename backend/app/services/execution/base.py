from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal

from app.schemas.execution import ExecutionRequest, ExecutionResult


class ExecutionBroker(ABC):
    @abstractmethod
    def place_order(self, request: ExecutionRequest) -> ExecutionResult:
        raise NotImplementedError

    @abstractmethod
    def get_balance(self) -> tuple[Decimal, Decimal]:  # balance, equity
        raise NotImplementedError
