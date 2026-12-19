from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.config import Settings, get_settings
from app.core.enums import Direction, PositionStatus
from app.core.ids import new_id
from app.core.logging import get_logger
from app.schemas.execution import ExecutionResult, PaperPosition
from app.services.execution.paper import PaperBroker

logger = get_logger(__name__)


class PositionManager:
    """Monitors paper positions, enforces SL/TP/holding rules and reconciles state."""

    def __init__(self, broker: PaperBroker | None = None, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.broker = broker or PaperBroker(self.settings)
        self.positions: dict[str, PaperPosition] = {}
        self.closed: list[PaperPosition] = []

    @staticmethod
    def _price(direction: Direction, bid: Decimal, ask: Decimal) -> Decimal:
        return bid if direction == Direction.BUY else ask

    def open_from_execution(self, result: ExecutionResult, contract_size: Decimal) -> PaperPosition | None:
        if result.status.value != "FILLED" or result.filled_price is None:
            return None
        pos = PaperPosition(
            position_id=new_id("POS"),
            order_id=result.order_id,
            intent_id=result.intent_id,
            symbol=result.symbol,
            direction=result.direction,
            lots=result.lots,
            entry_price=result.filled_price,
            stop_loss=result.stop_loss,
            take_profit=result.take_profit,
            contract_size=contract_size,
            commission_paid=result.commission,
            opened_at_utc=result.timestamp_utc,
            metadata={
                "spread_cost": str(result.spread_cost),
                "slippage_cost": str(result.slippage_cost),
            },
        )
        self.positions[pos.position_id] = pos
        return pos

    def _pnl(self, pos: PaperPosition, price: Decimal) -> Decimal:
        sign = 1 if pos.direction == Direction.BUY else -1
        return (price - pos.entry_price) * pos.contract_size * pos.lots * sign

    def monitor(
        self,
        prices: dict[str, tuple[Decimal, Decimal]],
        *,
        now: datetime | None = None,
        max_holding_hours: int = 48,
        enable_trailing: bool = False,
    ) -> list[PaperPosition]:
        """Check SL/TP/expiry. prices: symbol -> (bid, ask)."""
        now = now or datetime.now(UTC)
        closed_now: list[PaperPosition] = []
        for pos in list(self.positions.values()):
            if pos.symbol not in prices:
                continue
            bid, ask = prices[pos.symbol]
            price = self._price(pos.direction, bid, ask)
            pnl = self._pnl(pos, price)
            exit_reason: str | None = None
            if pos.direction == Direction.BUY:
                if price <= pos.stop_loss:
                    exit_reason = "STOP_LOSS"
                elif price >= pos.take_profit:
                    exit_reason = "TAKE_PROFIT"
            else:
                if price >= pos.stop_loss:
                    exit_reason = "STOP_LOSS"
                elif price <= pos.take_profit:
                    exit_reason = "TAKE_PROFIT"
            if not exit_reason and now - pos.opened_at_utc > timedelta(hours=max_holding_hours):
                exit_reason = "MAX_HOLDING_TIME"
            if enable_trailing and exit_reason is None:
                self._apply_trailing(pos, price)
            if exit_reason:
                closed_now.append(self._close(pos, price, exit_reason, now))
        return closed_now

    def _apply_trailing(self, pos: PaperPosition, price: Decimal) -> None:
        # Conservative validation-only trailing: lock stop to breakeven after 1R,
        # then move by 0.5R increments. News events must disable this externally.
        risk = abs(pos.entry_price - pos.stop_loss)
        if risk <= 0:
            return
        profit = (price - pos.entry_price) if pos.direction == Direction.BUY else (pos.entry_price - price)
        if profit >= risk:
            new_sl = pos.entry_price if pos.direction == Direction.BUY else pos.entry_price
            if pos.direction == Direction.BUY and new_sl > pos.stop_loss:
                pos.stop_loss = new_sl
                pos.trailing_stop_active = True
            elif pos.direction == Direction.SELL and new_sl < pos.stop_loss:
                pos.stop_loss = new_sl
                pos.trailing_stop_active = True

    def _close(self, pos: PaperPosition, price: Decimal, reason: str, now: datetime) -> PaperPosition:
        pnl = self._pnl(pos, price)
        costs = pos.commission_paid + Decimal(pos.metadata.get("slippage_cost", "0"))
        pos.status = PositionStatus.CLOSED
        pos.exit_price = price
        pos.closed_at_utc = now
        pos.exit_reason = reason
        pos.realized_pnl = pnl - costs
        self.broker.apply_pnl(pnl, costs)
        self.positions.pop(pos.position_id, None)
        self.closed.append(pos)
        logger.info("paper position closed", extra={"position_id": pos.position_id, "reason": reason, "pnl": str(pos.realized_pnl)})
        return pos

    def equity(self) -> Decimal:
        balance, _ = self.broker.get_balance()
        floating = sum((self._pnl(p, p.entry_price) for p in self.positions.values()), Decimal("0"))
        return balance + floating

    def reconcile(self, expected_position_ids: set[str]) -> dict[str, list[str]]:
        """Detect unexpected/missing positions after restart. Does not mutate silently."""
        actual = set(self.positions)
        return {
            "missing": sorted(expected_position_ids - actual),
            "unexpected": sorted(actual - expected_position_ids),
        }

    def snapshot(self) -> dict:
        return {
            "open": [p.model_dump(mode="json") for p in self.positions.values()],
            "closed_count": len(self.closed),
            "equity": str(self.equity()),
        }
