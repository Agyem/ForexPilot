from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.core.enums import MarketRegime, Timeframe, TradingSession
from app.schemas.market import CandleSeries


class IndicatorSet(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    symbol: str
    timeframe: Timeframe
    ema20: Decimal | None = None
    ema50: Decimal | None = None
    ema200: Decimal | None = None
    rsi14: Decimal | None = None
    macd: Decimal | None = None
    macd_signal: Decimal | None = None
    macd_hist: Decimal | None = None
    adx: Decimal | None = None
    plus_di: Decimal | None = None
    minus_di: Decimal | None = None
    atr: Decimal | None = None
    last_close: Decimal | None = None
    last_candle_time: datetime | None = None


@dataclass(frozen=True)
class RegimeResult:
    regime: MarketRegime
    confidence: Decimal
    reasons: tuple[str, ...]


def trading_session(ts_utc: datetime) -> TradingSession:
    hour = ts_utc.hour
    # Simplified UTC session map; requirement is detection, not a broker calendar.
    if 0 <= hour < 7:
        return TradingSession.ASIA
    if 7 <= hour < 12:
        return TradingSession.LONDON
    if 12 <= hour < 16:
        return TradingSession.LONDON_NEW_YORK_OVERLAP
    if 16 <= hour < 21:
        return TradingSession.NEW_YORK
    return TradingSession.OFF_HOURS


def analyze(series: CandleSeries) -> IndicatorSet:
    from app.services.intelligence.indicators import adx, atr, ema, last, macd, rsi

    candles = series.candles
    closes = [c.close for c in candles]
    e20, e50, e200 = ema(closes, 20), ema(closes, 50), ema(closes, 200)
    r14 = rsi(closes, 14)
    m = macd(closes)
    a = atr(candles, 14)
    d = adx(candles, 14)
    return IndicatorSet(
        symbol=series.symbol,
        timeframe=series.timeframe,
        ema20=last(e20),
        ema50=last(e50),
        ema200=last(e200),
        rsi14=last(r14),
        macd=last(m.macd),
        macd_signal=last(m.signal),
        macd_hist=last(m.histogram),
        adx=last(d.adx),
        plus_di=last(d.plus_di),
        minus_di=last(d.minus_di),
        atr=last(a),
        last_close=closes[-1] if closes else None,
        last_candle_time=candles[-1].time_utc if candles else None,
    )


def classify_regime(ind: IndicatorSet, spread_points: Decimal, max_spread: Decimal) -> RegimeResult:
    reasons: list[str] = []
    if spread_points > max_spread:
        return RegimeResult(MarketRegime.UNCERTAIN, Decimal("0.9"), ("excessive spread",))
    if ind.ema20 is None or ind.ema50 is None or ind.atr is None or ind.last_close is None:
        return RegimeResult(MarketRegime.UNCERTAIN, Decimal("0.4"), ("insufficient indicator history",))
    atr_pct = ind.atr / ind.last_close if ind.last_close else Decimal("0")
    if atr_pct > Decimal("0.015"):
        return RegimeResult(MarketRegime.HIGH_VOLATILITY, Decimal("0.7"), ("ATR > 1.5% of price",))
    if atr_pct < Decimal("0.002"):
        return RegimeResult(MarketRegime.LOW_VOLATILITY, Decimal("0.6"), ("ATR < 0.2% of price",))
    if ind.adx is not None and ind.adx >= Decimal("20"):
        if ind.ema20 > ind.ema50 and (ind.ema200 is None or ind.last_close > ind.ema200):
            return RegimeResult(MarketRegime.BULLISH_TREND, Decimal("0.7"), ("ADX>=20, EMA20>EMA50",))
        if ind.ema20 < ind.ema50 and (ind.ema200 is None or ind.last_close < ind.ema200):
            return RegimeResult(MarketRegime.BEARISH_TREND, Decimal("0.7"), ("ADX>=20, EMA20<EMA50",))
    reasons.append("no dominant directional structure")
    return RegimeResult(MarketRegime.SIDEWAYS, Decimal("0.5"), tuple(reasons))
