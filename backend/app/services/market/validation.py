from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.enums import Timeframe
from app.core.errors import DataValidationError
from app.schemas.market import Candle, CandleSeries

TF_MINUTES: dict[Timeframe, int] = {
    Timeframe.M15: 15,
    Timeframe.H1: 60,
    Timeframe.H4: 240,
}


def expected_gap_minutes(tf: Timeframe) -> int:
    return TF_MINUTES[tf]


def tf_from_mt5(tf_value: int) -> Timeframe:
    # Official MetaTrader5 constants: M15=15, H1=16385, H4=16388.
    mapping = {15: Timeframe.M15, 16385: Timeframe.H1, 16388: Timeframe.H4}
    if tf_value not in mapping:
        raise DataValidationError(f"Unsupported MT5 timeframe value: {tf_value}")
    return mapping[tf_value]


def validate_candles(
    symbol: str,
    timeframe: Timeframe,
    raw: list[dict],
    *,
    source: str,
    retrieved_at_utc: datetime | None = None,
    allow_incomplete: bool = False,
    max_staleness_seconds: int | None = None,
) -> CandleSeries:
    """Validate, normalize, dedupe, sort and record candle metadata.

    `raw` dict keys: time_utc (datetime or int epoch seconds), open/high/low/close,
    tick_volume, spread, real_volume optional.
    Unfinished candles are excluded by default.
    Missing periods are reported; they are never silently filled.
    """
    retrieved = retrieved_at_utc or datetime.now(UTC)
    if raw is None:
        raise DataValidationError(f"Null candle payload for {symbol} {timeframe}")
    if not isinstance(raw, list):
        raise DataValidationError(f"Candle payload must be a list for {symbol} {timeframe}")

    parsed: list[Candle] = []
    seen_times: set[datetime] = set()
    duplicates = 0
    incomplete_excluded = 0

    for idx, row in enumerate(raw):
        if not isinstance(row, dict):
            raise DataValidationError(f"Candle row {idx} is not a mapping for {symbol} {timeframe}")
        try:
            t = row["time_utc"]
            if isinstance(t, (int, float)):
                ts = datetime.fromtimestamp(float(t), UTC)
            elif isinstance(t, datetime):
                ts = t if t.tzinfo else t.replace(tzinfo=UTC)
                ts = ts.astimezone(UTC)
            else:
                raise ValueError("bad timestamp")
            gap = expected_gap_minutes(timeframe)
            minute = (ts.minute // gap) * gap
            ts = ts.replace(minute=minute, second=0, microsecond=0)

            o = _dec(row["open"])
            h = _dec(row["high"])
            l = _dec(row["low"])
            c = _dec(row["close"])
            tv = int(row.get("tick_volume", 0))
            sp = int(row.get("spread", 0))
            rv = int(row.get("real_volume", 0))
        except (KeyError, TypeError, ValueError) as exc:
            raise DataValidationError(f"Invalid candle row {idx} for {symbol} {timeframe}: {exc}") from exc

        if min(o, h, l, c) <= 0:
            raise DataValidationError(f"Non-positive price in candle row {idx} for {symbol}")
        if h < max(o, c, l) or l > min(o, c, h):
            raise DataValidationError(f"OHLC invariant violated in candle row {idx} for {symbol}")
        if sp < 0 or tv < 0 or rv < 0:
            raise DataValidationError(f"Negative volume/spread in candle row {idx} for {symbol}")

        is_closed = bool(row.get("is_closed", True))
        if not is_closed and not allow_incomplete:
            incomplete_excluded += 1
            continue

        if ts in seen_times:
            duplicates += 1
            continue
        seen_times.add(ts)

        parsed.append(
            Candle(
                symbol=symbol,
                timeframe=timeframe,
                time_utc=ts,
                open=o,
                high=h,
                low=l,
                close=c,
                tick_volume=tv,
                spread=sp,
                real_volume=rv,
                source=source,
                retrieved_at_utc=retrieved,
                is_closed=is_closed,
            )
        )

    parsed.sort(key=lambda c: c.time_utc)
    if not parsed:
        raise DataValidationError(f"No usable candles for {symbol} {timeframe}")

    gap = timedelta(minutes=expected_gap_minutes(timeframe))
    missing: list[datetime] = []
    for prev, curr in zip(parsed, parsed[1:]):
        cursor = prev.time_utc + gap
        while cursor < curr.time_utc:
            missing.append(cursor)
            cursor += gap

    latest = parsed[-1].time_utc
    age = (retrieved - latest).total_seconds()
    if max_staleness_seconds is not None and age > max_staleness_seconds:
        from app.core.errors import StaleDataError

        raise StaleDataError(
            f"Stale {timeframe} candles for {symbol}: latest={latest.isoformat()} age={age:.0f}s"
        )

    return CandleSeries(
        symbol=symbol,
        timeframe=timeframe,
        candles=parsed,
        source=source,
        retrieved_at_utc=retrieved,
        expected_gap_minutes=expected_gap_minutes(timeframe),
        missing_periods=missing,
        duplicate_count=duplicates,
        incomplete_excluded=incomplete_excluded,
    )


def _dec(value: object) -> "Decimal":
    from decimal import Decimal

    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        return Decimal(value.strip())
    raise ValueError(f"cannot convert {value!r} to Decimal")
