from __future__ import annotations

import os
from decimal import Decimal
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_engine, require_admin, require_api_key, set_engine
from app.core.config import Settings, get_settings
from app.core.enums import Direction, MarketRegime, Timeframe, TradingSession
from app.core.errors import LiveTradingDisabledError, RiskRejectedError
from app.db.session import Base, SessionLocal, engine as sa_engine, init_db
from app.main import app
from app.schemas.execution import ExecutionRequest
from app.schemas.market import SymbolSpec
from app.schemas.signals import AIAssessment, MLResult, Opportunity
from app.services.ai.evaluator import AIContext, AIEvaluator
from app.services.engine import AutonomousEngine
from app.services.execution.mt5_adapter import MT5ExecutionAdapter
from app.services.execution.paper import PaperBroker
from app.services.intelligence.registry import IndicatorSet
from app.services.market.mt5_client import MT5Client
from app.services.market.validation import validate_candles
from app.services.ml.model import MLPredictor
from app.services.portfolio.manager import PositionManager
from app.services.risk.engine import RiskEngine
from app.services.strategies.base import StrategySignal
from app.services.strategies.trend_continuation import TrendContinuation


def _spec():
    return SymbolSpec(
        canonical="EURUSD", broker_symbol="EURUSD", digits=5, point=Decimal("0.00001"),
        contract_size=Decimal("100000"), min_lot=Decimal("0.01"), max_lot=Decimal("10"),
        lot_step=Decimal("0.01"), tick_size=Decimal("0.00001"), trade_mode="FULL",
        commission_per_lot=Decimal("3.5"), currency_base="EUR", currency_profit="USD", source="TEST",
    )


def _opp(symbol="EURUSD", direction=Direction.BUY, rr=Decimal("2.0"), ml_dir=Direction.BUY, ml_prob=Decimal("0.7"), ai_dir=Direction.BUY, spread=Decimal("10")):
    now = datetime.now(UTC)
    if direction == Direction.BUY:
        entry, sl, tp = Decimal("1.10000"), Decimal("1.09500"), Decimal("1.11000")
    else:
        entry, sl, tp = Decimal("1.10000"), Decimal("1.10500"), Decimal("1.09000")
    sig = StrategySignal(
        symbol=symbol, direction=direction, strategy_id="TREND_CONTINUATION", timeframe=Timeframe.M15,
        entry_reference=entry, stop_loss_reference=sl, take_profit_reference=tp, reward_to_risk=rr,
        supporting_indicators={}, invalidating_conditions=[], timestamp_utc=now, expires_at_utc=now + timedelta(minutes=30),
    )
    return Opportunity(
        symbol=symbol, strategy_signal=sig, regime=MarketRegime.BULLISH_TREND, regime_confidence=Decimal("0.7"),
        session=TradingSession.LONDON, ml=MLResult(available=True, probability=ml_prob, direction=ml_dir),
        ai=AIAssessment(approved_direction=ai_dir, reasoning_summary="ok"), spread_points=spread, evaluated_at_utc=now,
    )


def test_mt5_connection_failure_returns_false():
    class BadMT5:
        def initialize(self, **kwargs): return False
        def last_error(self): return (-1, "no terminal")
        def shutdown(self): pass
    client = MT5Client(settings=Settings(), mt5_module=BadMT5())
    assert client.initialize() is False
    assert client.connected is False


def test_multi_timeframe_alignment_wait():
    indicators = {
        Timeframe.H4: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.H4, ema20=Decimal("1.2"), ema50=Decimal("1.1"), last_close=Decimal("1.2")),
        Timeframe.H1: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.H1, ema20=Decimal("1.0"), ema50=Decimal("1.1"), macd_hist=Decimal("-0.1"), last_close=Decimal("1.0")),
        Timeframe.M15: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.M15, rsi14=Decimal("60"), atr=Decimal("0.001"), last_close=Decimal("1.1")),
    }
    sig = TrendContinuation().evaluate("EURUSD", indicators)
    assert sig.direction == Direction.WAIT


def test_ml_prediction_failure_abstains():
    predictor = MLPredictor(Settings())
    # no model, no sklearn training done -> abstain
    res = predictor.predict({Timeframe.M15: None}, Decimal("10"))  # type: ignore[arg-type]
    assert res.available is False
    assert res.direction == Direction.WAIT


def test_ai_timeout_fails_safe_to_wait(monkeypatch):
    settings = Settings(ai_enabled=True, ai_timeout_seconds=1)
    class SlowProvider:
        def evaluate(self, context):
            import time; time.sleep(2)
            return {"decision": "BUY", "reasoning_summary": "late", "conflicting_signals": [], "market_risk": "LOW", "invalidating_conditions": []}
    ev = AIEvaluator(settings, provider=SlowProvider())
    ctx = AIContext(symbol="EURUSD", regime="BULLISH_TREND", session="LONDON", spread_points="10", strategy_directions=["BUY"], ml_direction="BUY")
    import asyncio
    res = asyncio.run(ev.evaluate(ctx))
    assert res.approved_direction == Direction.WAIT
    assert res.failed is True


def test_ai_invalid_output_fails_safe_to_wait():
    settings = Settings(ai_enabled=True)
    class BadProvider:
        def evaluate(self, context):
            return {"decision": "MAYBE"}  # invalid
    ev = AIEvaluator(settings, provider=BadProvider())
    ctx = AIContext(symbol="EURUSD", regime="BULLISH_TREND", session="LONDON", spread_points="10", strategy_directions=["BUY"], ml_direction="BUY")
    res = ev.evaluate_sync(ctx)
    assert res.approved_direction == Direction.WAIT
    assert res.failed is True


def test_spread_rejection():
    settings = Settings(live_trading_enabled=False, trading_mode="PAPER", max_spread_points=Decimal("10"))
    risk = RiskEngine(settings)
    opp = _opp(spread=Decimal("50"))
    opp.rejected = True
    opp.rejection_reasons = ["spread exceeds limit"]
    with pytest.raises(RiskRejectedError) as e:
        risk.validate(opp, _spec(), equity=Decimal("10000"), intent_id="s1")
    assert e.value.reason == "OPPORTUNITY_REJECTED"


def test_correlated_exposure_rejected():
    settings = Settings(live_trading_enabled=False, trading_mode="PAPER", max_correlated_positions=1)
    risk = RiskEngine(settings)
    # register one EUR position
    from app.services.risk.engine import OpenRiskPosition
    risk.register_position(OpenRiskPosition(position_id="p1", symbol="EURUSD", direction=Direction.BUY, lots=Decimal("0.1"), entry_price=Decimal("1.1"), stop_loss=Decimal("1.09"), current_price=Decimal("1.1"), currency="EUR"))
    opp = _opp(symbol="EURGBP")  # shares EUR
    with pytest.raises(RiskRejectedError) as e:
        risk.validate(opp, _spec(), equity=Decimal("10000"), intent_id="c1")
    assert e.value.reason == "CORRELATED_EXPOSURE"


def test_paper_sl_tp_execution():
    broker = PaperBroker(Settings(live_trading_enabled=False, trading_mode="PAPER"))
    pm = PositionManager(broker, Settings(live_trading_enabled=False, trading_mode="PAPER"))
    req = ExecutionRequest(
        intent_id="t1", symbol="EURUSD", direction=Direction.BUY, lots=Decimal("0.1"),
        entry_reference=Decimal("1.10000"), stop_loss=Decimal("1.09500"), take_profit=Decimal("1.11000"),
        bid=Decimal("1.10000"), ask=Decimal("1.10010"), point=Decimal("0.00001"),
        contract_size=Decimal("100000"), commission_per_lot=Decimal("3.5"), timestamp_utc=datetime.now(UTC),
    )
    res = broker.place_order(req)
    pos = pm.open_from_execution(res, Decimal("100000"))
    assert pos is not None
    # hit TP
    closed = pm.monitor({"EURUSD": (Decimal("1.11020"), Decimal("1.11030"))}, now=datetime.now(UTC))
    assert len(closed) == 1
    assert closed[0].exit_reason == "TAKE_PROFIT"
    assert closed[0].realized_pnl > 0

    # SL case
    req2 = ExecutionRequest(
        intent_id="t2", symbol="EURUSD", direction=Direction.BUY, lots=Decimal("0.1"),
        entry_reference=Decimal("1.10000"), stop_loss=Decimal("1.09500"), take_profit=Decimal("1.11000"),
        bid=Decimal("1.10000"), ask=Decimal("1.10010"), point=Decimal("0.00001"),
        contract_size=Decimal("100000"), commission_per_lot=Decimal("3.5"), timestamp_utc=datetime.now(UTC),
    )
    res2 = broker.place_order(req2)
    pos2 = pm.open_from_execution(res2, Decimal("100000"))
    closed2 = pm.monitor({"EURUSD": (Decimal("1.09490"), Decimal("1.09500"))}, now=datetime.now(UTC))
    assert closed2[0].exit_reason == "STOP_LOSS"


def test_restart_recovery():
    # use a temp sqlite file
    db_path = os.path.abspath("./data/test_recovery.db")
    os.makedirs("./data", exist_ok=True)
    if os.path.exists(db_path):
        os.remove(db_path)
    settings = Settings(live_trading_enabled=False, trading_mode="PAPER", database_url=f"sqlite+pysqlite:///{db_path}")
    # create tables on this engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    eng = create_engine(settings.database_url, connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    e1 = AutonomousEngine(settings=settings, db_session=Session, use_mock=True)
    # manually insert an open position row to simulate restart state
    from app.models.trading import PositionRow
    from app.core.ids import new_id
    with Session() as db:
        db.add(PositionRow(
            position_id="POS_REC1", order_id="ORD1", decision_id="DEC1", symbol="EURUSD", direction="BUY",
            lots=Decimal("0.10"), entry_price=Decimal("1.1000"), stop_loss=Decimal("1.0950"), take_profit=Decimal("1.1100"),
            status="OPEN", opened_at_utc=datetime.now(UTC),
        ))
        db.commit()
    e2 = AutonomousEngine(settings=settings, db_session=Session, use_mock=True)
    result = e2.recover()
    assert result["recovered"] == 1
    assert "POS_REC1" in e2.positions.positions
    eng.dispose()
    try:
        os.remove(db_path)
    except PermissionError:
        pass


def test_api_auth_and_control():
    get_settings.cache_clear()
    settings = Settings(live_trading_enabled=False, trading_mode="PAPER", api_key="k", admin_api_key="a")
    # Patch get_settings used by deps
    from app.api import deps
    def _gs(): return settings
    deps.get_settings = _gs  # type: ignore
    engine = AutonomousEngine(settings=settings, db_session=None, use_mock=True)
    set_engine(engine)
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/bot/status").status_code == 401
    ok = {"X-API-Key": "k"}
    r = client.get("/api/v1/bot/status", headers=ok)
    assert r.status_code == 200
    assert r.json()["risk"]["live_trading_enabled"] is False
    assert client.post("/api/v1/bot/pause", headers=ok).status_code == 403
    r = client.post("/api/v1/bot/pause", headers={**ok, "X-Admin-API-Key": "a"})
    assert r.status_code == 200
    assert r.json()["state"] == "PAUSED"
    # restore
    deps.get_settings = get_settings  # type: ignore
    set_engine(None)
