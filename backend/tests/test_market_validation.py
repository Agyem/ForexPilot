from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.enums import Timeframe
from app.core.errors import DataValidationError, StaleDataError
from app.services.market.validation import validate_candles


def _rows(start: datetime, count: int, step_min: int = 15):
    rows = []
    price = Decimal("1.1000")
    for i in range(count):
        t = start + timedelta(minutes=step_min * i)
        o = price + Decimal(i) * Decimal("0.0001")
        c = o + Decimal("0.0002")
        rows.append(
            {
                "time_utc": t,
                "open": o,
                "high": c + Decimal("0.0001"),
                "low": o - Decimal("0.0001"),
                "close": c,
                "tick_volume": 100 + i,
                "spread": 10,
                "real_volume": 0,
                "is_closed": True,
            }
        )
    return rows


def test_validate_candles_sorts_dedupes_and_excludes_incomplete():
    start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    rows = _rows(start, 3)
    rows.append(rows[1])  # duplicate
    rows.append({**rows[2], "time_utc": rows[2]["time_utc"] + timedelta(minutes=15), "is_closed": False})
    rows = list(reversed(rows))
    series = validate_candles("EURUSD", Timeframe.M15, rows, source="TEST", retrieved_at_utc=start + timedelta(hours=1))
    assert len(series.candles) == 3
    assert series.duplicate_count == 1
    assert series.incomplete_excluded == 1
    assert series.candles[0].time_utc < series.candles[-1].time_utc


def test_validate_candles_detects_missing_periods():
    start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    rows = _rows(start, 2) + _rows(start + timedelta(minutes=45), 2)  # missing 00:30
    series = validate_candles("EURUSD", Timeframe.M15, rows, source="TEST", retrieved_at_utc=start + timedelta(hours=2))
    assert series.missing_periods == [start + timedelta(minutes=30)]


def test_validate_candles_rejects_invalid_ohlc():
    start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    rows = _rows(start, 2)
    rows[1]["high"] = Decimal("0.5")
    with pytest.raises(DataValidationError):
        validate_candles("EURUSD", Timeframe.M15, rows, source="TEST", retrieved_at_utc=start + timedelta(hours=1))


def test_validate_candles_rejects_stale_data():
    start = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    rows = _rows(start, 3)
    with pytest.raises(StaleDataError):
        validate_candles(
            "EURUSD", Timeframe.M15, rows, source="TEST",
            retrieved_at_utc=start + timedelta(hours=5), max_staleness_seconds=300,
        )
