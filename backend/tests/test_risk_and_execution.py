from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.core.config import Settings
from app.core.enums import Direction, MarketRegime, TradingSession
from app.core.errors import LiveTradingDisabledError, RiskRejectedError
from app.schemas.execution import ExecutionRequest
from app.schemas.market import SymbolSpec
from app.schemas.signals import AIAssessment, MLResult, Opportunity
from app.services.execution.mt5_adapter import MT5ExecutionAdapter
from app.services.execution.paper import PaperBroker
from app.services.risk.engine import RiskEngine
from app.services.strategies.base import StrategySignal


def _spec() -> SymbolSpec:
    return SymbolSpec(
        canonical="EURUSD",
        broker_symbol="EURUSD",
        digits=5,
        point=Decimal("0.00001"),
        contract_size=Decimal("100000"),
        min_lot=Decimal("0.01"),
        max_lot=Decimal("10"),
        lot_step=Decimal("0.01"),
        tick_size=Decimal("0.00001"),
        trade_mode="FULL",
        commission_per_lot=Decimal("3.5"),
        currency_base="EUR",
        currency_profit="USD",
        source="TEST",
    )


def _opportunity() -> Opportunity:
    now = datetime.now(UTC)
    sig = StrategySignal(
        symbol="EURUSD",
        direction=Direction.BUY,
        strategy_id="TREND_CONTINUATION",
        timeframe="M15",  # coerced by pydantic
        entry_reference=Decimal("1.10000"),
        stop_loss_reference=Decimal("1.09500"),
        take_profit_reference=Decimal("1.11000"),
        reward_to_risk=Decimal("2.0"),
        supporting_indicators={},
        invalidating_conditions=[],
        timestamp_utc=now,
        expires_at_utc=now.replace(hour=23, minute=59),
    )
    return Opportunity(
        symbol="EURUSD",
        strategy_signal=sig,
        regime=MarketRegime.BULLISH_TREND,
        regime_confidence=Decimal("0.7"),
        session=TradingSession.LONDON,
        ml=MLResult(available=True, probability=Decimal("0.7"), direction=Direction.BUY),
        ai=AIAssessment(approved_direction=Direction.BUY, reasoning_summary="ok"),
        spread_points=Decimal("10"),
        evaluated_at_utc=now,
    )


def test_position_size_uses_half_percent_risk():
    settings = Settings(live_trading_enabled=False, trading_mode="PAPER")
    risk = RiskEngine(settings)
    lots = risk.position_size(
        equity=Decimal("10000"),
        entry=Decimal("1.10000"),
        stop_loss=Decimal("1.09500"),
        spec=_spec(),
    )
    # 0.5% of 10,000 = 50. Stop distance 0.005 * 100000 = 500 per lot => 0.1 lot
    assert lots == Decimal("0.10")


def test_daily_loss_lockout_blocks_trading():
    settings = Settings(live_trading_enabled=False, trading_mode="PAPER")
    risk = RiskEngine(settings)
    risk.new_day(Decimal("10000"))
    risk.state.realized_pnl_today = Decimal("-250")  # 2.5% loss
    with pytest.raises(RiskRejectedError) as exc:
        risk.validate(_opportunity(), _spec(), equity=Decimal("9750"), intent_id="x1")
    assert exc.value.reason == "RISK_LOCKED"


def test_duplicate_intent_rejected():
    settings = Settings(live_trading_enabled=False, trading_mode="PAPER")
    risk = RiskEngine(settings)
    opp = _opportunity()
    risk.validate(opp, _spec(), equity=Decimal("10000"), intent_id="same")
    with pytest.raises(RiskRejectedError) as exc:
        risk.validate(opp, _spec(), equity=Decimal("10000"), intent_id="same")
    assert exc.value.reason == "DUPLICATE_INTENT"


def test_paper_broker_rejects_duplicate_and_fills():
    broker = PaperBroker(Settings(live_trading_enabled=False, trading_mode="PAPER"))
    req = ExecutionRequest(
        intent_id="i1",
        symbol="EURUSD",
        direction=Direction.BUY,
        lots=Decimal("0.1"),
        entry_reference=Decimal("1.10000"),
        stop_loss=Decimal("1.09500"),
        take_profit=Decimal("1.11000"),
        bid=Decimal("1.10000"),
        ask=Decimal("1.10010"),
        point=Decimal("0.00001"),
        contract_size=Decimal("100000"),
        commission_per_lot=Decimal("3.5"),
        timestamp_utc=datetime.now(UTC),
    )
    first = broker.place_order(req)
    second = broker.place_order(req)
    assert first.status.value == "FILLED"
    assert second.status.value == "REJECTED"
    assert second.message == "duplicate intent"


def test_mt5_execution_adapter_is_disabled():
    adapter = MT5ExecutionAdapter()
    with pytest.raises(LiveTradingDisabledError):
        adapter.place_order(None)  # type: ignore[arg-type]
