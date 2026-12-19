from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.core.enums import Direction, OrderStatus, PositionStatus


class ExecutionRequest(BaseModel):
    intent_id: str
    symbol: str
    direction: Direction
    lots: Decimal
    entry_reference: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    bid: Decimal
    ask: Decimal
    point: Decimal
    contract_size: Decimal
    commission_per_lot: Decimal
    timestamp_utc: datetime


class ExecutionResult(BaseModel):
    order_id: str
    intent_id: str
    symbol: str
    direction: Direction
    status: OrderStatus
    filled_price: Decimal | None = None
    lots: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    commission: Decimal = Decimal("0")
    slippage_cost: Decimal = Decimal("0")
    spread_cost: Decimal = Decimal("0")
    message: str = ""
    timestamp_utc: datetime


class PaperPosition(BaseModel):
    position_id: str
    order_id: str
    intent_id: str
    symbol: str
    direction: Direction
    lots: Decimal
    entry_price: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    contract_size: Decimal
    commission_paid: Decimal
    opened_at_utc: datetime
    status: PositionStatus = PositionStatus.OPEN
    exit_price: Decimal | None = None
    closed_at_utc: datetime | None = None
    exit_reason: str = ""
    realized_pnl: Decimal = Decimal("0")
    trailing_stop_active: bool = False
    metadata: dict = Field(default_factory=dict)
