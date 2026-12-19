from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.schemas.market import Candle

ZERO = Decimal("0")
ONE = Decimal("1")


def sma(values: list[Decimal], period: int) -> list[Decimal | None]:
    if period <= 0:
        raise ValueError("period must be positive")
    out: list[Decimal | None] = [None] * len(values)
    running = ZERO
    for i, v in enumerate(values):
        running += v
        if i >= period:
            running -= values[i - period]
        if i >= period - 1:
            out[i] = running / Decimal(period)
    return out


def ema(values: list[Decimal], period: int) -> list[Decimal | None]:
    if period <= 0 or len(values) < period:
        return [None] * len(values)
    alpha = Decimal(2) / Decimal(period + 1)
    out: list[Decimal | None] = [None] * len(values)
    seed = sum(values[:period], ZERO) / Decimal(period)
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(values)):
        prev = alpha * values[i] + (ONE - alpha) * prev
        out[i] = prev
    return out


def rsi(values: list[Decimal], period: int = 14) -> list[Decimal | None]:
    if len(values) <= period:
        return [None] * len(values)
    out: list[Decimal | None] = [None] * len(values)
    gains = [max(v - values[i - 1], ZERO) for i, v in enumerate(values) if i > 0]
    losses = [max(values[i - 1] - v, ZERO) for i, v in enumerate(values) if i > 0]
    avg_gain = sum(gains[:period], ZERO) / Decimal(period)
    avg_loss = sum(losses[:period], ZERO) / Decimal(period)

    def _rs(g: Decimal, l: Decimal) -> Decimal | None:
        if l == ZERO:
            return Decimal("100") if g > ZERO else Decimal("50")
        rs = g / l
        return Decimal("100") - (Decimal("100") / (ONE + rs))

    out[period] = _rs(avg_gain, avg_loss)
    for i in range(period + 1, len(values)):
        g = values[i] - values[i - 1]
        avg_gain = (avg_gain * Decimal(period - 1) + max(g, ZERO)) / Decimal(period)
        avg_loss = (avg_loss * Decimal(period - 1) + max(-g, ZERO)) / Decimal(period)
        out[i] = _rs(avg_gain, avg_loss)
    return out


def atr(candles: list[Candle], period: int = 14) -> list[Decimal | None]:
    if len(candles) <= period:
        return [None] * len(candles)
    trs: list[Decimal] = []
    for i, c in enumerate(candles):
        if i == 0:
            trs.append(c.high - c.low)
        else:
            prev = candles[i - 1].close
            trs.append(max(c.high - c.low, abs(c.high - prev), abs(c.low - prev)))
    out: list[Decimal | None] = [None] * len(candles)
    avg = sum(trs[:period], ZERO) / Decimal(period)
    out[period] = avg
    for i in range(period + 1, len(candles)):
        avg = (avg * Decimal(period - 1) + trs[i]) / Decimal(period)
        out[i] = avg
    return out


@dataclass(frozen=True)
class MACDResult:
    macd: list[Decimal | None]
    signal: list[Decimal | None]
    histogram: list[Decimal | None]


def macd(values: list[Decimal], fast: int = 12, slow: int = 26, signal: int = 9) -> MACDResult:
    ef = ema(values, fast)
    es = ema(values, slow)
    macd_line: list[Decimal | None] = []
    for a, b in zip(ef, es):
        macd_line.append(None if a is None or b is None else a - b)
    valid = [v for v in macd_line if v is not None]
    sig_valid = ema(valid, signal)
    sig: list[Decimal | None] = [None] * len(macd_line)
    j = 0
    for i, v in enumerate(macd_line):
        if v is not None:
            sig[i] = sig_valid[j]
            j += 1
    hist = [
        None if m is None or s is None else m - s
        for m, s in zip(macd_line, sig)
    ]
    return MACDResult(macd=macd_line, signal=sig, histogram=hist)


@dataclass(frozen=True)
class ADXResult:
    adx: list[Decimal | None]
    plus_di: list[Decimal | None]
    minus_di: list[Decimal | None]


def adx(candles: list[Candle], period: int = 14) -> ADXResult:
    if len(candles) <= period * 2:
        n = len(candles)
        return ADXResult([None] * n, [None] * n, [None] * n)
    plus_dm = [ZERO]
    minus_dm = [ZERO]
    trs = [candles[0].high - candles[0].low]
    for i in range(1, len(candles)):
        up = candles[i].high - candles[i - 1].high
        down = candles[i - 1].low - candles[i].low
        plus_dm.append(up if up > down and up > ZERO else ZERO)
        minus_dm.append(down if down > up and down > ZERO else ZERO)
        trs.append(
            max(
                candles[i].high - candles[i - 1].low,
                candles[i - 1].high - candles[i].low,
                candles[i].high - candles[i].low,
            )
        )
    n = len(candles)
    adx_vals: list[Decimal | None] = [None] * n
    pdi_vals: list[Decimal | None] = [None] * n
    mdi_vals: list[Decimal | None] = [None] * n
    tr = sum(trs[1 : period + 1], ZERO)
    pdm = sum(plus_dm[1 : period + 1], ZERO)
    mdm = sum(minus_dm[1 : period + 1], ZERO)
    dxs: list[Decimal] = []

    def _di(dm: Decimal, tr_val: Decimal) -> Decimal:
        return ZERO if tr_val == ZERO else Decimal("100") * dm / tr_val

    def _dx(p: Decimal, m: Decimal) -> Decimal:
        total = p + m
        if total == ZERO:
            return ZERO
        return Decimal("100") * abs(p - m) / total

    first = period
    pdi_vals[first] = _di(pdm, tr)
    mdi_vals[first] = _di(mdm, tr)
    dxs.append(_dx(pdi_vals[first], mdi_vals[first]))
    for i in range(period + 1, n):
        # Wilder smoothing: smoothed = smoothed - old/period + new.
        tr = tr - trs[i - period] / Decimal(period) + trs[i]
        pdm = pdm - plus_dm[i - period] / Decimal(period) + plus_dm[i]
        mdm = mdm - minus_dm[i - period] / Decimal(period) + minus_dm[i]
        pdi_vals[i] = _di(pdm, tr)
        mdi_vals[i] = _di(mdm, tr)
        dxs.append(_dx(pdi_vals[i], mdi_vals[i]))
        if len(dxs) >= period:
            adx_vals[i] = sum(dxs[-period:], ZERO) / Decimal(period)
    return ADXResult(adx=adx_vals, plus_di=pdi_vals, minus_di=mdi_vals)


def last(values: list[Decimal | None]) -> Decimal | None:
    for v in reversed(values):
        if v is not None:
            return v
    return None
