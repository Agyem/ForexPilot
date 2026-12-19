from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, ROUND_DOWN
from typing import Any

from app.core.config import Settings, get_settings
from app.core.enums import Direction
from app.core.errors import RiskRejectedError
from app.schemas.market import SymbolSpec
from app.schemas.signals import Opportunity

ZERO = Decimal("0")


@dataclass
class OpenRiskPosition:
    position_id: str
    symbol: str
    direction: Direction
    lots: Decimal
    entry_price: Decimal
    stop_loss: Decimal
    current_price: Decimal
    currency: str
    contract_size: Decimal = Decimal("100000")
    pnl_account: Decimal = ZERO
    risk_amount: Decimal = ZERO


@dataclass
class RiskState:
    starting_daily_equity: Decimal
    equity: Decimal
    realized_pnl_today: Decimal = ZERO
    floating_pnl: Decimal = ZERO
    costs_today: Decimal = ZERO
    day: str = ""
    locked: bool = False
    lock_reason: str = ""
    locked_at: datetime | None = None
    positions: dict[str, OpenRiskPosition] = field(default_factory=dict)
    used_lots: dict[str, Decimal] = field(default_factory=dict)
    processed_intents: set[str] = field(default_factory=set)

    @property
    def daily_pnl(self) -> Decimal:
        return self.realized_pnl_today + self.floating_pnl - self.costs_today

    @property
    def daily_loss_pct(self) -> Decimal:
        if self.starting_daily_equity <= ZERO:
            return Decimal("1")
        return max(ZERO, -self.daily_pnl / self.starting_daily_equity)

    @property
    def drawdown_pct(self) -> Decimal:
        if self.starting_daily_equity <= ZERO:
            return Decimal("1")
        return max(ZERO, (self.starting_daily_equity - self.equity) / self.starting_daily_equity)


class RiskEngine:
    """Independent risk authority. Every trade must be approved here."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.state = RiskState(
            starting_daily_equity=self.settings.paper_initial_balance,
            equity=self.settings.paper_initial_balance,
            day=datetime.now(UTC).date().isoformat(),
        )

    # ---------- state helpers ----------
    def new_day(self, equity: Decimal, *, now: datetime | None = None) -> None:
        day = (now or datetime.now(UTC)).date().isoformat()
        if day != self.state.day:
            self.state.day = day
            self.state.starting_daily_equity = equity
            self.state.realized_pnl_today = ZERO
            self.state.floating_pnl = ZERO
            self.state.costs_today = ZERO
            # Critical lockouts require manual reset; do not auto-clear.
        self.state.equity = equity

    def _check_lock(self) -> None:
        if self.state.locked:
            raise RiskRejectedError(
                "RISK_LOCKED",
                {"reason": self.state.lock_reason, "locked_at": self.state.locked_at.isoformat() if self.state.locked_at else None},
            )
        if self.state.daily_loss_pct >= self.settings.max_daily_loss:
            self.lock(f"daily loss limit breached: {self.state.daily_loss_pct:.4%}")
        if self.state.drawdown_pct >= self.settings.max_drawdown:
            self.lock(f"maximum drawdown breached: {self.state.drawdown_pct:.4%}")
        if self.state.locked:
            raise RiskRejectedError("RISK_LOCKED", {"reason": self.state.lock_reason})

    def lock(self, reason: str) -> None:
        if not self.state.locked:
            self.state.locked = True
            self.state.lock_reason = reason
            self.state.locked_at = datetime.now(UTC)

    def manual_reset(self, reason: str = "manual reset by administrator") -> None:
        self.state.locked = False
        self.state.lock_reason = ""
        self.state.locked_at = None
        self.state.processed_intents.clear()
        if reason:
            self.state.lock_reason = ""

    # ---------- sizing & validation ----------
    def position_size(
        self,
        *,
        equity: Decimal,
        entry: Decimal,
        stop_loss: Decimal,
        spec: SymbolSpec,
    ) -> Decimal:
        if entry <= ZERO or stop_loss <= ZERO:
            raise RiskRejectedError("INVALID_PRICE")
        risk_per_trade_amount = equity * self.settings.risk_per_trade
        price_risk = abs(entry - stop_loss)
        if price_risk <= ZERO:
            raise RiskRejectedError("INVALID_STOP_LOSS", {"reason": "stop distance is zero"})
        value_per_lot_price_unit = spec.contract_size
        raw_lots = risk_per_trade_amount / (price_risk * value_per_lot_price_unit)
        step = spec.lot_step if spec.lot_step > ZERO else Decimal("0.01")
        lots = (raw_lots / step).to_integral_value(rounding=ROUND_DOWN) * step
        lots = lots.quantize(step)
        if lots < spec.min_lot:
            raise RiskRejectedError(
                "LOT_BELOW_MINIMUM",
                {"lots": str(lots), "min_lot": str(spec.min_lot), "stop_distance": str(price_risk)},
            )
        if lots > spec.max_lot:
            lots = (spec.max_lot / step).to_integral_value(rounding=ROUND_DOWN) * step
        if lots <= ZERO:
            raise RiskRejectedError("INVALID_LOT_SIZE")
        return lots

    def _currency_exposure(self, add_currency: str, add_risk: Decimal) -> dict[str, Decimal]:
        out: dict[str, Decimal] = {}
        for p in self.state.positions.values():
            out[p.currency] = out.get(p.currency, ZERO) + p.risk_amount
        out[add_currency] = out.get(add_currency, ZERO) + add_risk
        return out

    def validate(self, opp: Opportunity, spec: SymbolSpec, *, equity: Decimal, intent_id: str) -> dict[str, Any]:
        """Approve or reject. Returns sizing details on approval."""
        self.new_day(equity)
        self._check_lock()
        if intent_id in self.state.processed_intents:
            raise RiskRejectedError("DUPLICATE_INTENT", {"intent_id": intent_id})
        sig = opp.strategy_signal
        if sig.direction not in {Direction.BUY, Direction.SELL}:
            raise RiskRejectedError("NO_TRADE_DIRECTION", {"direction": sig.direction.value})
        if opp.rejected:
            raise RiskRejectedError("OPPORTUNITY_REJECTED", {"reasons": opp.rejection_reasons})
        if len(self.state.positions) >= self.settings.max_open_positions:
            raise RiskRejectedError("MAX_OPEN_POSITIONS")
        same = sum(1 for p in self.state.positions.values() if p.symbol == opp.symbol)
        if same >= self.settings.max_positions_per_symbol:
            raise RiskRejectedError("MAX_SYMBOL_EXPOSURE", {"symbol": opp.symbol})
        # Correlated exposure: count open positions sharing a currency leg.
        legs = {opp.symbol[:3], opp.symbol[3:]}
        correlated = sum(
            1 for p in self.state.positions.values() if legs & {p.symbol[:3], p.symbol[3:]}
        )
        if correlated >= self.settings.max_correlated_positions:
            raise RiskRejectedError("CORRELATED_EXPOSURE", {"correlated": correlated})

        entry = sig.entry_reference
        lots = self.position_size(equity=equity, entry=entry, stop_loss=sig.stop_loss_reference, spec=spec)
        risk_amount = abs(entry - sig.stop_loss_reference) * spec.contract_size * lots
        exposure = self._currency_exposure(spec.currency_base, risk_amount)
        for currency, amount in exposure.items():
            if amount / equity > self.settings.max_risk_per_currency:
                raise RiskRejectedError("CURRENCY_RISK_LIMIT", {"currency": currency, "risk": str(amount)})

        notional = entry * spec.contract_size * lots
        # Conservative paper margin model: 1:20 leverage regardless of account leverage.
        required_margin = notional / Decimal("20")
        if required_margin > equity * Decimal("0.5"):
            raise RiskRejectedError("INSUFFICIENT_MARGIN", {"required": str(required_margin)})
        commission_estimate = spec.commission_per_lot * Decimal("2") * lots
        spread_cost = opp.spread_points * spec.point * spec.contract_size * lots
        self.state.processed_intents.add(intent_id)
        return {
            "approved": True,
            "lots": lots,
            "risk_amount": risk_amount,
            "commission_estimate": commission_estimate,
            "spread_cost_estimate": spread_cost,
            "required_margin": required_margin,
            "intent_id": intent_id,
            "stop_loss": sig.stop_loss_reference,
            "take_profit": sig.take_profit_reference,
        }

    def register_position(self, pos: OpenRiskPosition) -> None:
        self.state.positions[pos.position_id] = pos

    def update_position(self, position_id: str, current_price: Decimal) -> None:
        pos = self.state.positions.get(position_id)
        if pos:
            direction = 1 if pos.direction == Direction.BUY else -1
            pos.current_price = current_price
            pos.pnl_account = (current_price - pos.entry_price) * pos.contract_size * direction
            self._recompute_floating()

    def _recompute_floating(self) -> None:
        self.state.floating_pnl = sum((p.pnl_account for p in self.state.positions.values()), ZERO)

    def close_position(self, position_id: str, pnl: Decimal, costs: Decimal = ZERO) -> None:
        pos = self.state.positions.pop(position_id, None)
        if pos:
            self.state.realized_pnl_today += pnl
        self.state.costs_today += costs
        self._recompute_floating()
        self.state.equity += pnl - costs
        self.new_day(self.state.equity)

    def status(self) -> dict[str, Any]:
        return {
            "trading_mode": self.settings.trading_mode.value if hasattr(self.settings.trading_mode, "value") else self.settings.trading_mode,
            "live_trading_enabled": self.settings.live_trading_enabled,
            "equity": str(self.state.equity),
            "starting_daily_equity": str(self.state.starting_daily_equity),
            "daily_pnl": str(self.state.daily_pnl),
            "daily_loss_pct": str(self.state.daily_loss_pct),
            "max_daily_loss": str(self.settings.max_daily_loss),
            "risk_per_trade": str(self.settings.risk_per_trade),
            "locked": self.state.locked,
            "lock_reason": self.state.lock_reason,
            "open_positions": len(self.state.positions),
        }
