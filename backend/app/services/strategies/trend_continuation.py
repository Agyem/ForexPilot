from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from app.core.enums import Direction, Timeframe
from app.core.time import utc_now
from app.services.intelligence.registry import IndicatorSet
from app.services.strategies.base import StrategySignal


class TrendContinuation:
    STRATEGY_ID = "TREND_CONTINUATION"
    REQUIRED = (Timeframe.H4, Timeframe.H1, Timeframe.M15)

    def evaluate(self, symbol: str, indicators: dict[Timeframe, IndicatorSet]) -> StrategySignal:
        missing = [tf.value for tf in self.REQUIRED if tf not in indicators]
        if missing:
            raise ValueError(f"missing timeframes: {missing}")
        h4, h1, m15 = (indicators[tf] for tf in self.REQUIRED)
        now = utc_now()
        wait = StrategySignal(
            symbol=symbol,
            direction=Direction.WAIT,
            strategy_id=self.STRATEGY_ID,
            timeframe=Timeframe.M15,
            entry_reference=m15.last_close or Decimal("0"),
            stop_loss_reference=Decimal("0"),
            take_profit_reference=Decimal("0"),
            reward_to_risk=Decimal("0"),
            supporting_indicators=indicators,
            invalidating_conditions=["multi-timeframe conditions not met"],
            timestamp_utc=now,
            expires_at_utc=now + timedelta(minutes=30),
        )
        if any(v is None for v in [h4.ema20, h4.ema50, h1.ema20, h1.ema50, m15.rsi14, m15.atr, m15.last_close]):
            return wait

        assert h4.ema20 is not None and h4.ema50 is not None
        assert h1.ema20 is not None and h1.ema50 is not None
        assert m15.rsi14 is not None and m15.atr is not None and m15.last_close is not None

        bullish_h4 = h4.ema20 > h4.ema50 and (h4.ema200 is None or h4.last_close is None or h4.last_close > h4.ema200)
        bearish_h4 = h4.ema20 < h4.ema50 and (h4.ema200 is None or h4.last_close is None or h4.last_close < h4.ema200)
        bullish_h1 = h1.ema20 > h1.ema50 and (h1.macd_hist or Decimal("0")) > 0
        bearish_h1 = h1.ema20 < h1.ema50 and (h1.macd_hist or Decimal("0")) < 0

        if bullish_h4 and bullish_h1 and Decimal("50") <= m15.rsi14 <= Decimal("70"):
            direction = Direction.BUY
        elif bearish_h4 and bearish_h1 and Decimal("30") <= m15.rsi14 <= Decimal("50"):
            direction = Direction.SELL
        else:
            return wait

        atr = m15.atr
        entry = m15.last_close
        sl_dist = atr * Decimal("1.5")
        tp_dist = atr * Decimal("3.0")
        if direction == Direction.BUY:
            sl, tp = entry - sl_dist, entry + tp_dist
            invalid = ["H4 closes below EMA50", "RSI14 > 75", "spread widens beyond limit"]
        else:
            sl, tp = entry + sl_dist, entry - tp_dist
            invalid = ["H4 closes above EMA50", "RSI14 < 25", "spread widens beyond limit"]

        quality = Decimal("0.55")
        if h4.adx and h4.adx >= Decimal("25"):
            quality += Decimal("0.15")
        if h1.adx and h1.adx >= Decimal("20"):
            quality += Decimal("0.10")
        return StrategySignal(
            symbol=symbol,
            direction=direction,
            strategy_id=self.STRATEGY_ID,
            timeframe=Timeframe.M15,
            entry_reference=entry,
            stop_loss_reference=sl,
            take_profit_reference=tp,
            reward_to_risk=Decimal("2.0"),
            supporting_indicators=indicators,
            invalidating_conditions=invalid,
            quality_score=min(quality, Decimal("1")),
            timestamp_utc=now,
            expires_at_utc=now + timedelta(minutes=30),
        )
