from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.enums import Timeframe
from app.schemas.market import CandleSeries
from app.services.intelligence.indicators import adx, atr, ema, macd, rsi
from app.services.intelligence.registry import IndicatorSet, analyze, classify_regime, trading_session

FEATURE_VERSION = "fx-v1"


def feature_names() -> list[str]:
    return [
        "ema20_dist", "ema50_dist", "ema200_dist", "rsi14", "macd_hist_norm",
        "adx", "plus_di_minus_di", "atr_pct", "body_pct", "range_pct",
        "volatility_20", "spread_points", "regime_bull", "regime_bear",
        "session_london", "session_ny",
    ]


def build_features(
    series_by_tf: dict[Timeframe, CandleSeries],
    spread_points: Decimal,
    max_spread: Decimal,
) -> list[dict[str, float]]:
    """Build supervised rows using only information available at bar close.

    Label is intentionally not part of features; it is attached by the trainer from the NEXT closed bar.
    """
    m15 = series_by_tf.get(Timeframe.M15)
    if not m15 or len(m15.candles) < 60:
        return []
    candles = m15.candles
    closes = [c.close for c in candles]
    e20, e50, e200 = ema(closes, 20), ema(closes, 50), ema(closes, 200)
    r14 = rsi(closes, 14)
    m = macd(closes)
    a = atr(candles, 14)
    d = adx(candles, 14)
    ind_map = {tf: analyze(s) for tf, s in series_by_tf.items()}
    h1 = ind_map.get(Timeframe.H1)
    regime = classify_regime(h1 or ind_map[Timeframe.M15], spread_points, max_spread).regime
    rows: list[dict[str, float]] = []
    for i in range(50, len(candles) - 1):
        c = candles[i]
        px = float(c.close)
        rows.append(
            {
                "ema20_dist": float((c.close - e20[i]) / c.close) if e20[i] else 0.0,
                "ema50_dist": float((c.close - e50[i]) / c.close) if e50[i] else 0.0,
                "ema200_dist": float((c.close - e200[i]) / c.close) if e200[i] else 0.0,
                "rsi14": float(r14[i] or 50),
                "macd_hist_norm": float((m.histogram[i] or Decimal(0)) / c.close),
                "adx": float(d.adx[i] or 0),
                "plus_di_minus_di": float((d.plus_di[i] or 0) - (d.minus_di[i] or 0)),
                "atr_pct": float((a[i] or 0) / c.close),
                "body_pct": float(c.body / c.close),
                "range_pct": float(c.range / c.close),
                "volatility_20": float(
                    (max(x.high for x in candles[i - 19 : i + 1]) - min(x.low for x in candles[i - 19 : i + 1])) / c.close
                ),
                "spread_points": float(spread_points),
                "regime_bull": 1.0 if regime.value == "BULLISH_TREND" else 0.0,
                "regime_bear": 1.0 if regime.value == "BEARISH_TREND" else 0.0,
                "session_london": 1.0 if trading_session(c.time_utc).value in {"LONDON", "LONDON_NEW_YORK_OVERLAP"} else 0.0,
                "session_ny": 1.0 if trading_session(c.time_utc).value in {"NEW_YORK", "LONDON_NEW_YORK_OVERLAP"} else 0.0,
                "_time": c.time_utc,
                "_label": 1 if candles[i + 1].close > c.close else (2 if candles[i + 1].close < c.close else 0),
            }
        )
    return rows
