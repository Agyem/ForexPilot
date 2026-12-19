from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from app.core.enums import Direction, Timeframe
from app.core.time import utc_now
from app.schemas.market import CandleSeries
from app.services.intelligence.registry import IndicatorSet, analyze
from app.services.strategies.base import StrategySignal


class RangeReversal:
    STRATEGY_ID = "RANGE_REVERSAL"

    def evaluate(
        self,
        symbol: str,
        series_by_tf: dict[Timeframe, CandleSeries],
        indicators: dict[Timeframe, IndicatorSet],
        lookback: int = 40,
    ) -> StrategySignal:
        h1 = series_by_tf.get(Timeframe.H1)
        m15 = series_by_tf.get(Timeframe.M15)
        ind = indicators.get(Timeframe.M15)
        now = utc_now()
        if not h1 or not m15 or not ind or not ind.last_close or not ind.atr or not ind.rsi14:
            raise ValueError("range reversal requires H1/M15 series and M15 indicators")
        wait = StrategySignal(
            symbol=symbol,
            direction=Direction.WAIT,
            strategy_id=self.STRATEGY_ID,
            timeframe=Timeframe.M15,
            entry_reference=ind.last_close,
            stop_loss_reference=Decimal("0"),
            take_profit_reference=Decimal("0"),
            reward_to_risk=Decimal("0"),
            supporting_indicators=indicators,
            invalidating_conditions=["range conditions not met"],
            timestamp_utc=now,
            expires_at_utc=now + timedelta(minutes=30),
        )
        window = h1.candles[-lookback:]
        if len(window) < 20:
            return wait
        support = min(c.low for c in window)
        resistance = max(c.high for c in window)
        rng = resistance - support
        if rng <= 0:
            return wait
        pos = (ind.last_close - support) / rng
        near_support = pos <= Decimal("0.2")
        near_resistance = pos >= Decimal("0.8")
        exhaustion = ind.rsi14 <= Decimal("35") or ind.rsi14 >= Decimal("65")
        last = m15.candles[-1]
        prev = m15.candles[-2] if len(m15.candles) >= 2 else None
        bullish_confirm = last.close > last.open and (prev is None or last.close > prev.close)
        bearish_confirm = last.close < last.open and (prev is None or last.close < prev.close)

        if near_support and ind.rsi14 <= Decimal("35") and bullish_confirm:
            direction = Direction.BUY
            invalid = ["H1 closes below range support", "RSI14 > 60", "breakout closes outside range"]
        elif near_resistance and ind.rsi14 >= Decimal("65") and bearish_confirm:
            direction = Direction.SELL
            invalid = ["H1 closes above range resistance", "RSI14 < 40", "breakout closes outside range"]
        else:
            return wait
        if not exhaustion:
            return wait

        entry = ind.last_close
        sl_dist = ind.atr * Decimal("1.2")
        tp_dist = ind.atr * Decimal("1.8")
        if direction == Direction.BUY:
            sl, tp = entry - sl_dist, entry + tp_dist
        else:
            sl, tp = entry + sl_dist, entry - tp_dist
        return StrategySignal(
            symbol=symbol,
            direction=direction,
            strategy_id=self.STRATEGY_ID,
            timeframe=Timeframe.M15,
            entry_reference=entry,
            stop_loss_reference=sl,
            take_profit_reference=tp,
            reward_to_risk=Decimal("1.5"),
            supporting_indicators=indicators,
            invalidating_conditions=invalid,
            quality_score=Decimal("0.55") if ind.adx is None or ind.adx < Decimal("20") else Decimal("0.45"),
            timestamp_utc=now,
            expires_at_utc=now + timedelta(minutes=30),
        )
