from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_engine, require_admin, require_api_key
from app.core.enums import Timeframe
from app.db.session import get_db
from app.models.trading import DecisionRow, PositionRow
from app.services.engine import AutonomousEngine

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_api_key)])


def _engine() -> AutonomousEngine:
    return get_engine()


@router.get("/market/overview")
def market_overview(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    snapshots = engine.market.snapshots(count=60)
    return {
        "source": engine.market.source,
        "connection": engine.market.connection_status(),
        "symbols": [
            {
                "symbol": s.symbol,
                "broker_symbol": engine.market._symbols.get(s.symbol, s.symbol),
                "usable": s.is_usable,
                "error": s.error,
                "bid": str(s.quote.bid) if s.quote else None,
                "ask": str(s.quote.ask) if s.quote else None,
                "spread_points": str(s.quote.spread_points) if s.quote else None,
                "quote_time_utc": s.quote.timestamp_utc.isoformat() if s.quote else None,
                "stale": s.quote.stale if s.quote else None,
            }
            for s in snapshots
        ],
    }


@router.get("/market/mt5/status")
def mt5_status(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    return engine.market.connection_status()


@router.get("/market/prices")
def market_prices(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    snapshots = engine.market.snapshots(count=60)
    return {
        "prices": [
            s.quote.model_dump(mode="json")
            for s in snapshots
            if s.quote is not None
        ],
        "errors": {s.symbol: s.error for s in snapshots if s.error},
    }


@router.get("/market/candles")
def market_candles(
    symbol: str = Query(..., description="canonical symbol, e.g. EURUSD"),
    timeframe: Timeframe = Query(Timeframe.H1),
    limit: int = Query(200, ge=10, le=1000),
    engine: AutonomousEngine = Depends(_engine),
) -> dict[str, Any]:
    if symbol not in engine.settings.symbols:
        raise HTTPException(status_code=404, detail="unsupported symbol")
    snap = engine.market.snapshot(symbol, [timeframe], count=limit)
    series = snap.candles.get(timeframe)
    if series is None:
        raise HTTPException(status_code=502, detail=snap.error or "candles unavailable")
    return {
        "symbol": symbol,
        "timeframe": timeframe.value,
        "source": series.source,
        "retrieved_at_utc": series.retrieved_at_utc.isoformat(),
        "missing_periods": [t.isoformat() for t in series.missing_periods],
        "duplicate_count": series.duplicate_count,
        "incomplete_excluded": series.incomplete_excluded,
        "candles": [c.model_dump(mode="json") if hasattr(c, "model_dump") else {
            "time_utc": c.time_utc.isoformat(),
            "open": str(c.open), "high": str(c.high), "low": str(c.low), "close": str(c.close),
            "tick_volume": c.tick_volume, "spread": c.spread, "source": c.source,
        } for c in series.candles],
    }


@router.get("/market/regimes")
def market_regimes(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    from app.services.intelligence.registry import analyze, classify_regime

    out = []
    for snap in engine.market.snapshots(count=250):
        if not snap.is_usable:
            out.append({"symbol": snap.symbol, "regime": "UNCERTAIN", "error": snap.error})
            continue
        ind = analyze(snap.candles[Timeframe.H1])
        regime = classify_regime(ind, snap.quote.spread_points, engine.settings.max_spread_points)
        out.append({
            "symbol": snap.symbol,
            "regime": regime.regime.value,
            "confidence": str(regime.confidence),
            "reasons": list(regime.reasons),
        })
    return {"regimes": out}


@router.get("/intelligence/status")
def intelligence_status(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    return {
        "market_data_source": engine.market.source,
        "mt5": engine.market.connection_status(),
        "ml": {"model_version": "ml-baseline-v1", "available": engine.ml.usable},
        "ai": {"enabled": engine.settings.ai_enabled, "provider": engine.settings.ai_provider},
        "strategies": [engine.trend.STRATEGY_ID, engine.range.STRATEGY_ID],
    }


@router.get("/intelligence/signals")
def intelligence_signals(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    result = engine.cycle()
    return {"signals": result["results"], "ranking": result["ranking"]}


@router.get("/intelligence/decisions")
def intelligence_decisions(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.query(DecisionRow).order_by(DecisionRow.created_at_utc.desc()).limit(limit).all()
    return {
        "decisions": [
            {
                "decision_id": r.decision_id,
                "symbol": r.symbol,
                "status": r.status,
                "direction": r.final_direction,
                "created_at_utc": r.created_at_utc.isoformat(),
                "rejection_reasons": r.rejection_reasons,
                "exit_reason": r.exit_reason,
                "final_pnl": r.final_pnl,
            }
            for r in rows
        ]
    }


@router.get("/risk/status")
def risk_status(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    return engine.risk.status()


@router.get("/portfolio/positions")
def portfolio_positions(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    return engine.positions.snapshot()


@router.get("/portfolio/history")
def portfolio_history(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.query(PositionRow).filter(PositionRow.status == "CLOSED").order_by(PositionRow.closed_at_utc.desc()).limit(limit).all()
    return {
        "trades": [
            {
                "position_id": r.position_id,
                "symbol": r.symbol,
                "direction": r.direction,
                "entry_price": str(r.entry_price),
                "exit_price": str(r.exit_price) if r.exit_price is not None else None,
                "realized_pnl": str(r.realized_pnl) if r.realized_pnl is not None else None,
                "exit_reason": r.exit_reason,
                "closed_at_utc": r.closed_at_utc.isoformat() if r.closed_at_utc else None,
            }
            for r in rows
        ]
    }


@router.post("/bot/pause", dependencies=[Depends(require_admin)])
def bot_pause(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    return {"state": engine.pause().value}


@router.post("/bot/resume", dependencies=[Depends(require_admin)])
def bot_resume(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    state = engine.resume()
    if state.value == "DAILY_LOCKED":
        raise HTTPException(status_code=409, detail="daily risk lock requires manual reset")
    return {"state": state.value}


@router.post("/bot/emergency-stop", dependencies=[Depends(require_admin)])
def bot_emergency_stop(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    return {"state": engine.emergency_stop().value}


@router.get("/bot/status")
def bot_status(engine: AutonomousEngine = Depends(_engine)) -> dict[str, Any]:
    return engine.status()
