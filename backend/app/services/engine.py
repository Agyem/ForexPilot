from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.enums import BotState, Direction, Timeframe
from app.core.errors import RiskRejectedError
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.time import utc_now
from app.models.trading import BotStateRow, DecisionRow, OrderRow, PositionRow
from app.schemas.execution import ExecutionRequest
from app.schemas.market import MarketSnapshot
from app.schemas.signals import AIAssessment, MLResult, Opportunity
from app.services.ai.evaluator import AIContext, AIEvaluator
from app.services.event_log import (
    close_position_row,
    record_order,
    record_position,
    start_decision,
    update_decision,
)
from app.services.execution.paper import PaperBroker
from app.services.intelligence.registry import analyze, classify_regime, trading_session
from app.services.intelligence.ranking import OpportunityRanker
from app.services.ml.model import MLPredictor
from app.services.market.service import MarketDataService
from app.services.portfolio.manager import PositionManager
from app.services.risk.engine import OpenRiskPosition, RiskEngine
from app.services.strategies.range_reversal import RangeReversal
from app.services.strategies.trend_continuation import TrendContinuation

logger = get_logger(__name__)


class AutonomousEngine:
    """Connects market data -> analysis -> ranking -> risk -> paper execution."""

    def __init__(
        self,
        settings: Settings | None = None,
        db_session: sessionmaker[Session] | None = None,
        *,
        use_mock: bool | None = None,
    ):
        self.settings = settings or get_settings()
        self.db_session = db_session
        self.market = MarketDataService(self.settings, use_mock=use_mock)
        self.risk = RiskEngine(self.settings)
        self.broker = PaperBroker(self.settings)
        self.positions = PositionManager(self.broker, self.settings)
        self.ml = MLPredictor(self.settings)
        self.ai = AIEvaluator(self.settings)
        self.ranker = OpportunityRanker(self.settings)
        self.trend = TrendContinuation()
        self.range = RangeReversal()
        self.state = BotState.RUNNING
        self._cycle_count = 0
        self._last_cycle: datetime | None = None

    # ---------- control ----------
    def pause(self) -> BotState:
        self.state = BotState.PAUSED
        self._persist_bot_state()
        return self.state

    def resume(self) -> BotState:
        if self.risk.state.locked:
            return BotState.DAILY_LOCKED
        self.state = BotState.RUNNING
        self._persist_bot_state()
        return self.state

    def emergency_stop(self) -> BotState:
        self.state = BotState.EMERGENCY_STOPPED
        self.risk.lock("emergency stop triggered by operator")
        self._persist_bot_state()
        return self.state

    def _persist_bot_state(self) -> None:
        if self.db_session is None:
            return
        with self.db_session() as db:
            db.add(BotStateRow(state=self.state.value, frozen=self.state != BotState.RUNNING, payload={"cycles": self._cycle_count}))
            db.commit()

    def status(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "cycles": self._cycle_count,
            "last_cycle_utc": self._last_cycle.isoformat() if self._last_cycle else None,
            "market_data_source": self.market.source,
            "risk": self.risk.status(),
            "paper_portfolio": self.positions.snapshot(),
        }

    # ---------- recovery ----------
    def recover(self) -> dict[str, Any]:
        """Hydrate open paper positions from persistent state after restart."""
        if self.db_session is None:
            return {"recovered": 0}
        expected: set[str] = set()
        with self.db_session() as db:
            rows = db.query(PositionRow).filter(PositionRow.status == "OPEN").all()
            bot = db.query(BotStateRow).order_by(BotStateRow.id.desc()).first()
            if bot and bot.state in {BotState.PAUSED.value, BotState.EMERGENCY_STOPPED.value}:
                self.state = BotState(bot.state)
            for row in rows:
                pos = PaperPositionLike.from_row(row)
                self.positions.positions[pos.position_id] = pos
                self.risk.register_position(
                    OpenRiskPosition(
                        position_id=pos.position_id,
                        symbol=pos.symbol,
                        direction=pos.direction,
                        lots=pos.lots,
                        entry_price=pos.entry_price,
                        stop_loss=pos.stop_loss,
                        current_price=pos.entry_price,
                        currency=pos.symbol[:3],
                    )
                )
                expected.add(pos.position_id)
        result = self.positions.reconcile(expected)
        logger.info("restart recovery completed", extra={"recovered": len(expected), "issues": result})
        return {"recovered": len(expected), **result}

    # ---------- analysis ----------
    def _evaluate_symbol(self, symbol: str, snap: MarketSnapshot) -> Opportunity | None:
        tf_series = {tf: s for tf, s in snap.candles.items()}
        indicators = {tf: analyze(s) for tf, s in tf_series.items()}
        if any(tf not in indicators for tf in (Timeframe.H4, Timeframe.H1, Timeframe.M15)):
            raise ValueError("missing required timeframes")
        trend_signal = self.trend.evaluate(symbol, indicators)
        range_signal = self.range.evaluate(symbol, tf_series, indicators)
        # Select the highest-quality candidate; WAIT candidates are still logged by caller.
        signal = trend_signal if trend_signal.quality_score >= range_signal.quality_score else range_signal
        h1 = indicators.get(Timeframe.H1)
        regime_result = classify_regime(h1, snap.quote.spread_points if snap.quote else Decimal("999"), self.settings.max_spread_points)
        ml = self.ml.predict(tf_series, snap.quote.spread_points if snap.quote else Decimal("999"))
        now = utc_now()
        context = AIContext(
            symbol=symbol,
            regime=regime_result.regime.value,
            session=trading_session(now).value,
            spread_points=str(snap.quote.spread_points if snap.quote else "unknown"),
            strategy_directions=[trend_signal.direction.value, range_signal.direction.value],
            ml_direction=ml.direction.value,
            ml_probability=str(ml.probability) if ml.probability is not None else None,
            indicators={tf.value: str(ind.last_close or "") for tf, ind in indicators.items()},
            invalidating_conditions=list(signal.invalidating_conditions),
        )
        ai = self.ai.evaluate_sync(context)
        opp = Opportunity(
            symbol=symbol,
            strategy_signal=signal,
            regime=regime_result.regime,
            regime_confidence=regime_result.confidence,
            session=trading_session(now),
            ml=ml,
            ai=ai,
            spread_points=snap.quote.spread_points if snap.quote else Decimal("999"),
            evaluated_at_utc=now,
        )
        opp.metadata = {
            "trend_signal": trend_signal,
            "range_signal": range_signal,
        }
        return opp

    def _intent_id(self, opp: Opportunity) -> str:
        return f"{opp.symbol}-{opp.strategy_signal.strategy_id}-{opp.strategy_signal.direction.value}-{opp.strategy_signal.timestamp_utc.isoformat()}"

    def _has_executed_intent(self, db: Session, intent_id: str) -> bool:
        return db.query(OrderRow).filter(OrderRow.intent_id == intent_id).first() is not None

    def cycle(self) -> dict[str, Any]:
        if self.state not in {BotState.RUNNING, BotState.DAILY_LOCKED}:
            return {"skipped": True, "reason": self.state.value}
        self._cycle_count += 1
        self._last_cycle = utc_now()
        account = self.market.account()
        self.risk.new_day(account.equity)
        results: list[dict[str, Any]] = []
        opportunities: list[Opportunity] = []

        for snap in self.market.snapshots():
            db_for_decision: Session | None = None
            if self.db_session is not None:
                db_for_decision = self.db_session()
                decision_id = start_decision(db_for_decision, snap.symbol, snap)
            else:
                decision_id = new_id("DEC")

            if snap.error or not snap.is_usable:
                rejection = [snap.error or "snapshot unusable"]
                if db_for_decision:
                    update_decision(
                        db_for_decision,
                        decision_id,
                        status="SKIPPED",
                        rejection_reasons=rejection,
                        final_direction=Direction.WAIT.value,
                    )
                    db_for_decision.close()
                results.append({"symbol": snap.symbol, "decision": Direction.WAIT.value, "reasons": rejection})
                continue

            try:
                opp = self._evaluate_symbol(snap.symbol, snap)
                if opp is None:
                    raise ValueError("opportunity evaluation returned nothing")
                opportunities.append(opp)
                sig = opp.strategy_signal
                intent_id = self._intent_id(opp)
                if db_for_decision:
                    update_decision(
                        db_for_decision,
                        decision_id,
                        status="ANALYZED",
                        strategy_output={
                            "selected": sig,
                            "trend": opp.metadata["trend_signal"],
                            "range": opp.metadata["range_signal"],
                        },
                        ml_output=opp.ml,
                        ai_assessment=opp.ai,
                    )
                if sig.direction == Direction.WAIT:
                    reason = ["strategy returned WAIT"]
                    if db_for_decision:
                        update_decision(db_for_decision, decision_id, status="SKIPPED", rejection_reasons=reason)
                    results.append({"symbol": snap.symbol, "decision": Direction.WAIT.value, "reasons": reason})
                    continue

                spec = self.market.spec(snap.symbol)
                risk_result = self.risk.validate(opp, spec, equity=account.equity, intent_id=intent_id)
                if db_for_decision:
                    update_decision(db_for_decision, decision_id, status="APPROVED", risk_decision=risk_result, intent_id=intent_id)

                duplicate = False
                if db_for_decision:
                    duplicate = self._has_executed_intent(db_for_decision, intent_id)
                    if duplicate:
                        update_decision(
                            db_for_decision,
                            decision_id,
                            status="RISK_REJECTED",
                            rejection_reasons=["duplicate order intent"],
                            risk_decision={"approved": False, "reason": "duplicate order intent"},
                        )
                if duplicate:
                    results.append({"symbol": snap.symbol, "decision": Direction.WAIT.value, "reasons": ["duplicate order intent"]})
                    continue

                assert snap.quote is not None
                exec_req = ExecutionRequest(
                    intent_id=intent_id,
                    symbol=snap.symbol,
                    direction=sig.direction,
                    lots=risk_result["lots"],
                    entry_reference=sig.entry_reference,
                    stop_loss=risk_result["stop_loss"],
                    take_profit=risk_result["take_profit"],
                    bid=snap.quote.bid,
                    ask=snap.quote.ask,
                    point=spec.point,
                    contract_size=spec.contract_size,
                    commission_per_lot=spec.commission_per_lot,
                    timestamp_utc=utc_now(),
                )
                exec_result = self.broker.place_order(exec_req)
                if db_for_decision:
                    record_order(db_for_decision, decision_id=decision_id, intent_id=intent_id, result=exec_result)
                if exec_result.status.value == "FILLED":
                    pos = self.positions.open_from_execution(exec_result, spec.contract_size)
                    if pos is None:
                        raise ValueError("execution result verified as FILLED but position was not created")
                    self.risk.register_position(
                        OpenRiskPosition(
                            position_id=pos.position_id,
                            symbol=pos.symbol,
                            direction=pos.direction,
                            lots=pos.lots,
                            entry_price=pos.entry_price,
                            stop_loss=pos.stop_loss,
                            current_price=pos.entry_price,
                            currency=pos.symbol[:3],
                            contract_size=pos.contract_size,
                            risk_amount=risk_result["risk_amount"],
                        )
                    )
                    if db_for_decision:
                        record_position(db_for_decision, decision_id=decision_id, position=pos, order_id=exec_result.order_id)
                        update_decision(
                            db_for_decision,
                            decision_id,
                            status="EXECUTED_PAPER",
                            execution_result=exec_result,
                            position_changes={"opened": pos.position_id},
                        )
                    results.append({"symbol": snap.symbol, "decision": sig.direction.value, "order_id": exec_result.order_id, "lots": str(risk_result["lots"])})
                else:
                    if db_for_decision:
                        update_decision(
                            db_for_decision,
                            decision_id,
                            status="EXECUTION_FAILED",
                            execution_result=exec_result,
                            rejection_reasons=[exec_result.message],
                        )
                    results.append({"symbol": snap.symbol, "decision": Direction.WAIT.value, "reasons": [exec_result.message]})
            except RiskRejectedError as exc:
                logger.info("risk rejected", extra={"symbol": snap.symbol, "reason": exc.reason})
                if db_for_decision:
                    update_decision(
                        db_for_decision,
                        decision_id,
                        status="RISK_REJECTED",
                        rejection_reasons=[exc.reason],
                        risk_decision={"approved": False, "reason": exc.reason, "details": exc.details},
                    )
                results.append({"symbol": snap.symbol, "decision": Direction.WAIT.value, "reasons": [exc.reason]})
            except Exception as exc:
                logger.error("cycle error", extra={"symbol": snap.symbol, "error": str(exc)})
                if db_for_decision:
                    update_decision(db_for_decision, decision_id, status="SKIPPED", rejection_reasons=[str(exc)])
                results.append({"symbol": snap.symbol, "decision": Direction.WAIT.value, "reasons": [str(exc)]})
            finally:
                if db_for_decision:
                    db_for_decision.close()

        if self.risk.state.locked and self.state == BotState.RUNNING:
            self.state = BotState.DAILY_LOCKED
        self.ranker.rank(opportunities)
        self.monitor_positions()
        if self.risk.state.locked and self.state == BotState.RUNNING:
            self.state = BotState.DAILY_LOCKED
        self._persist_bot_state()
        return {
            "cycle": self._cycle_count,
            "timestamp_utc": self._last_cycle.isoformat() if self._last_cycle else None,
            "state": self.state.value,
            "results": results,
            "ranking": [
                {
                    "symbol": o.symbol,
                    "direction": o.strategy_signal.direction.value,
                    "score": str(o.rank_score),
                    "rejected": o.rejected,
                    "reasons": o.rejection_reasons,
                }
                for o in opportunities
            ],
        }

    def monitor_positions(self) -> list[dict[str, Any]]:
        prices: dict[str, tuple[Decimal, Decimal]] = {}
        for snap in self.market.snapshots():
            if snap.quote:
                prices[snap.symbol] = (snap.quote.bid, snap.quote.ask)
        closed = self.positions.monitor(prices, now=utc_now())
        for pos in closed:
            self.risk.close_position(pos.position_id, pos.realized_pnl)
            if self.db_session is not None:
                with self.db_session() as db:
                    close_position_row(
                        db,
                        position_id=pos.position_id,
                        exit_price=pos.exit_price or Decimal("0"),
                        reason=pos.exit_reason,
                        pnl=pos.realized_pnl,
                    )
                    row = db.query(DecisionRow).join(OrderRow, OrderRow.decision_id == DecisionRow.decision_id).filter(OrderRow.order_id == pos.order_id).first()
                    if row:
                        update_decision(
                            db,
                            row.decision_id,
                            status="EXECUTED_PAPER",
                            exit_reason=pos.exit_reason,
                            final_pnl=str(pos.realized_pnl),
                        )
            if self.risk.state.locked and self.state == BotState.RUNNING:
                self.state = BotState.DAILY_LOCKED
                self._persist_bot_state()
        return [p.model_dump(mode="json") for p in closed]


class PaperPositionLike:
    """Reconstruct a PaperPosition from persisted row (same shape as manager state)."""

    @staticmethod
    def from_row(row: PositionRow):
        from app.core.enums import PositionStatus
        from app.schemas.execution import PaperPosition

        return PaperPosition(
            position_id=row.position_id,
            order_id=row.order_id,
            intent_id="",
            symbol=row.symbol,
            direction=Direction(row.direction),
            lots=Decimal(str(row.lots)),
            entry_price=Decimal(str(row.entry_price)),
            stop_loss=Decimal(str(row.stop_loss)),
            take_profit=Decimal(str(row.take_profit)),
            contract_size=Decimal("100000"),
            commission_paid=Decimal("0"),
            opened_at_utc=row.opened_at_utc.replace(tzinfo=UTC) if row.opened_at_utc.tzinfo is None else row.opened_at_utc.astimezone(UTC),
            status=PositionStatus.OPEN,
        )
