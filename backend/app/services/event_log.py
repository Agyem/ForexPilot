from __future__ import annotations

from dataclasses import asdict, is_dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.enums import Direction
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.time import utc_now
from app.models.trading import DecisionRow, OrderRow, PositionRow

logger = get_logger(__name__)


def _json(obj: Any) -> Any:
    if obj is None:
        return None
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if is_dataclass(obj) and not isinstance(obj, type):
        return _json(asdict(obj))
    if isinstance(obj, dict):
        return {k: _json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json(v) for v in obj]
    if isinstance(obj, Decimal):
        return str(obj)
    return obj


def start_decision(db: Session, symbol: str, snapshot: Any) -> str:
    decision_id = new_id("DEC")
    db.add(
        DecisionRow(
            decision_id=decision_id,
            symbol=symbol,
            status="COLLECTED",
            final_direction=Direction.WAIT.value,
            market_snapshot=_json(snapshot),
            rejection_reasons=[],
        )
    )
    db.commit()
    return decision_id


def update_decision(db: Session, decision_id: str, **kwargs: Any) -> None:
    row = db.get(DecisionRow, decision_id)
    if not row:
        logger.warning("decision row missing", extra={"decision_id": decision_id})
        return
    for key, value in kwargs.items():
        if hasattr(row, key):
            setattr(row, key, _json(value))
    db.commit()


def record_order(
    db: Session,
    *,
    decision_id: str,
    intent_id: str,
    result: Any,
) -> None:
    payload = _json(result)
    db.add(
        OrderRow(
            order_id=payload["order_id"] or new_id("REJ"),
            intent_id=intent_id,
            decision_id=decision_id,
            symbol=payload["symbol"],
            direction=payload["direction"],
            lots=payload["lots"],
            status=payload["status"],
            filled_price=payload.get("filled_price"),
            payload=payload,
        )
    )
    db.commit()


def record_position(db: Session, *, decision_id: str, position: Any, order_id: str) -> None:
    p = _json(position)
    db.add(
        PositionRow(
            position_id=p["position_id"],
            order_id=order_id,
            decision_id=decision_id,
            symbol=p["symbol"],
            direction=p["direction"],
            lots=p["lots"],
            entry_price=p["entry_price"],
            stop_loss=p["stop_loss"],
            take_profit=p["take_profit"],
            status=p["status"],
            opened_at_utc=utc_now(),
        )
    )
    db.commit()


def close_position_row(db: Session, *, position_id: str, exit_price: Decimal, reason: str, pnl: Decimal) -> None:
    row = db.get(PositionRow, position_id)
    if row:
        row.status = "CLOSED"
        row.exit_price = float(exit_price)
        row.exit_reason = reason
        row.realized_pnl = float(pnl)
        row.closed_at_utc = utc_now()
        db.commit()
