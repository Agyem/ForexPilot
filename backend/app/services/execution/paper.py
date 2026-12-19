from __future__ import annotations

from decimal import Decimal

from app.core.config import Settings, get_settings
from app.core.enums import Direction, OrderStatus
from app.core.ids import new_id
from app.core.logging import get_logger
from app.schemas.execution import ExecutionRequest, ExecutionResult

logger = get_logger(__name__)


class PaperBroker:
    """Broker-independent paper execution with spread/commission/slippage modeling."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.balance = self.settings.paper_initial_balance
        self._equity = self.balance
        self._intents: set[str] = set()
        self._orders: dict[str, ExecutionResult] = {}

    def place_order(self, request: ExecutionRequest) -> ExecutionResult:
        if request.intent_id in self._intents:
            return ExecutionResult(
                order_id="", intent_id=request.intent_id, symbol=request.symbol,
                direction=request.direction, status=OrderStatus.REJECTED,
                lots=request.lots, stop_loss=request.stop_loss, take_profit=request.take_profit,
                message="duplicate intent", timestamp_utc=request.timestamp_utc,
            )
        if request.lots <= 0 or request.ask <= 0 or request.bid <= 0 or request.bid > request.ask:
            return ExecutionResult(
                order_id="", intent_id=request.intent_id, symbol=request.symbol,
                direction=request.direction, status=OrderStatus.REJECTED,
                lots=request.lots, stop_loss=request.stop_loss, take_profit=request.take_profit,
                message="invalid request prices/lots", timestamp_utc=request.timestamp_utc,
            )
        error: str | None = None
        if request.direction == Direction.BUY:
            if not request.stop_loss < request.ask < request.take_profit:
                error = "BUY SL/TP invalid relative to ask"
            fill = request.ask + self.settings.paper_slippage_points * request.point
        else:
            if not request.take_profit < request.bid < request.stop_loss:
                error = "SELL SL/TP invalid relative to bid"
            fill = request.bid - self.settings.paper_slippage_points * request.point
        if error is not None:
            return ExecutionResult(
                order_id="", intent_id=request.intent_id, symbol=request.symbol,
                direction=request.direction, status=OrderStatus.REJECTED,
                lots=request.lots, stop_loss=request.stop_loss, take_profit=request.take_profit,
                message=error, timestamp_utc=request.timestamp_utc,
            )

        commission = request.commission_per_lot * request.lots
        slippage_cost = abs(fill - (request.ask if request.direction == Direction.BUY else request.bid)) * request.contract_size * request.lots
        spread_cost = (request.ask - request.bid) * request.contract_size * request.lots
        result = ExecutionResult(
            order_id=new_id("ORD"),
            intent_id=request.intent_id,
            symbol=request.symbol,
            direction=request.direction,
            status=OrderStatus.FILLED,
            filled_price=fill,
            lots=request.lots,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            commission=commission,
            slippage_cost=slippage_cost,
            spread_cost=spread_cost,
            message="paper fill",
            timestamp_utc=request.timestamp_utc,
        )
        self._intents.add(request.intent_id)
        self._orders[result.order_id] = result
        logger.info("paper order filled", extra={"order_id": result.order_id, "symbol": request.symbol, "lots": str(request.lots)})
        return result

    def apply_pnl(self, pnl: Decimal, costs: Decimal = Decimal("0")) -> None:
        self.balance += pnl - costs

    def get_balance(self) -> tuple[Decimal, Decimal]:
        return self.balance, self._equity

    def set_equity(self, equity: Decimal) -> None:
        self._equity = equity
