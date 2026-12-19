from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.enums import Direction, MarketRegime, Timeframe
from app.schemas.market import Candle
from app.services.intelligence.indicators import atr, ema, macd, rsi
from app.services.intelligence.registry import IndicatorSet, analyze, classify_regime
from app.services.market.validation import validate_candles
from app.services.market.mock import deterministic_mock_candles
from app.services.strategies.trend_continuation import TrendContinuation
from app.services.strategies.range_reversal import RangeReversal


def _series(symbol="EURUSD", tf=Timeframe.M15, count=300):
    rows = deterministic_mock_candles(symbol, tf, count)
    return validate_candles(symbol, tf, rows, source="TEST", retrieved_at_utc=datetime.now(UTC))


def test_indicators_produce_values():
    series = _series()
    closes = [c.close for c in series.candles]
    assert ema(closes, 20)[-1] is not None
    assert rsi(closes, 14)[-1] is not None
    m = macd(closes)
    assert m.macd[-1] is not None
    assert atr(series.candles, 14)[-1] is not None


def test_regime_classification_uncertain_on_missing():
    ind = IndicatorSet(symbol="EURUSD", timeframe=Timeframe.H1)
    regime = classify_regime(ind, Decimal("10"), Decimal("30"))
    assert regime.regime == MarketRegime.UNCERTAIN


def test_trend_continuation_returns_wait_when_not_aligned():
    indicators = {
        Timeframe.H4: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.H4, ema20=Decimal("1.1"), ema50=Decimal("1.2"), last_close=Decimal("1.1")),
        Timeframe.H1: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.H1, ema20=Decimal("1.1"), ema50=Decimal("1.2"), macd_hist=Decimal("-0.1"), last_close=Decimal("1.1")),
        Timeframe.M15: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.M15, rsi14=Decimal("70"), atr=Decimal("0.001"), last_close=Decimal("1.1")),
    }
    signal = TrendContinuation().evaluate("EURUSD", indicators)
    assert signal.direction == Direction.WAIT


def test_trend_continuation_returns_buy_when_aligned():
    indicators = {
        Timeframe.H4: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.H4, ema20=Decimal("1.2"), ema50=Decimal("1.1"), ema200=Decimal("1.0"), adx=Decimal("30"), last_close=Decimal("1.2")),
        Timeframe.H1: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.H1, ema20=Decimal("1.2"), ema50=Decimal("1.1"), macd_hist=Decimal("0.01"), adx=Decimal("25"), last_close=Decimal("1.2")),
        Timeframe.M15: IndicatorSet(symbol="EURUSD", timeframe=Timeframe.M15, rsi14=Decimal("60"), atr=Decimal("0.0010"), last_close=Decimal("1.1000")),
    }
    signal = TrendContinuation().evaluate("EURUSD", indicators)
    assert signal.direction == Direction.BUY
    assert signal.stop_loss_reference < signal.entry_reference < signal.take_profit_reference


def test_range_reversal_returns_structured_signal():
    series = {
        Timeframe.H1: _series("EURUSD", Timeframe.H1, 200),
        Timeframe.M15: _series("EURUSD", Timeframe.M15, 200),
    }
    indicators = {tf: analyze(s) for tf, s in series.items()}
    signal = RangeReversal().evaluate("EURUSD", series, indicators)
    assert signal.strategy_id == "RANGE_REVERSAL"
    assert signal.direction in {Direction.BUY, Direction.SELL, Direction.WAIT}
