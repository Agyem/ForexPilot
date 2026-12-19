from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, JSON, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class CandleRow(Base):
    __tablename__ = "candles"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    timeframe: Mapped[str] = mapped_column(String(8), index=True)
    time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    open: Mapped[float] = mapped_column(Numeric(20, 10))
    high: Mapped[float] = mapped_column(Numeric(20, 10))
    low: Mapped[float] = mapped_column(Numeric(20, 10))
    close: Mapped[float] = mapped_column(Numeric(20, 10))
    tick_volume: Mapped[int] = mapped_column()
    spread: Mapped[int] = mapped_column()
    source: Mapped[str] = mapped_column(String(32))
    retrieved_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = {"sqlite_autoincrement": True}


class DecisionRow(Base):
    __tablename__ = "decisions"

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    intent_id: Mapped[str | None] = mapped_column(String(64), index=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), index=True)
    status: Mapped[str] = mapped_column(String(32))
    final_direction: Mapped[str] = mapped_column(String(8))
    market_snapshot: Mapped[dict] = mapped_column(JSON)
    strategy_output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ml_output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ai_assessment: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    risk_decision: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    execution_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    position_changes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    rejection_reasons: Mapped[list | None] = mapped_column(JSON, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    final_pnl: Mapped[str | None] = mapped_column(String(32), nullable=True)


class OrderRow(Base):
    __tablename__ = "orders"

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    intent_id: Mapped[str] = mapped_column(String(64), index=True)
    decision_id: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(8))
    lots: Mapped[float] = mapped_column(Numeric(20, 8))
    status: Mapped[str] = mapped_column(String(16))
    filled_price: Mapped[float | None] = mapped_column(Numeric(20, 10), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class PositionRow(Base):
    __tablename__ = "positions"

    position_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(64), index=True)
    decision_id: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(8))
    lots: Mapped[float] = mapped_column(Numeric(20, 8))
    entry_price: Mapped[float] = mapped_column(Numeric(20, 10))
    stop_loss: Mapped[float] = mapped_column(Numeric(20, 10))
    take_profit: Mapped[float] = mapped_column(Numeric(20, 10))
    status: Mapped[str] = mapped_column(String(16), index=True)
    exit_price: Mapped[float | None] = mapped_column(Numeric(20, 10), nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    realized_pnl: Mapped[float | None] = mapped_column(Numeric(20, 10), nullable=True)
    opened_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BotStateRow(Base):
    __tablename__ = "bot_state"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    state: Mapped[str] = mapped_column(String(32))
    frozen: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
