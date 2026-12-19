from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.enums import Timeframe
from app.schemas.market import AccountInfo, PriceQuote, SymbolSpec
from app.services.market.validation import expected_gap_minutes

BASE_PRICES = {
    "EURUSD": Decimal("1.0850"),
    "GBPUSD": Decimal("1.2700"),
    "USDJPY": Decimal("148.50"),
    "USDCHF": Decimal("0.9050"),
    "AUDUSD": Decimal("0.6600"),
    "NZDUSD": Decimal("0.6100"),
    "USDCAD": Decimal("1.3500"),
}

PIPS = {"USDJPY": Decimal("0.01"), "EURUSD": Decimal("0.0001"), "GBPUSD": Decimal("0.0001"), "USDCHF": Decimal("0.0001"), "AUDUSD": Decimal("0.0001"), "NZDUSD": Decimal("0.0001"), "USDCAD": Decimal("0.0001")}


def deterministic_mock_candles(symbol: str, timeframe: Timeframe, count: int = 500) -> list[dict]:
    gap = expected_gap_minutes(timeframe)
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    # Floor to timeframe boundary in UTC.
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    minutes_since_epoch = int((now - epoch).total_seconds() // 60)
    floored = minutes_since_epoch - (minutes_since_epoch % gap)
    latest = epoch + timedelta(minutes=floored)
    seed = int(hashlib.md5(f"{symbol}-{timeframe}".encode()).hexdigest()[:8], 16)
    base = BASE_PRICES.get(symbol, Decimal("1.0000"))
    pip = PIPS.get(symbol, Decimal("0.0001"))
    rows: list[dict] = []
    for i in range(count):
        ts = latest - timedelta(minutes=gap * (count - i))
        phase = (seed % 1000) / 1000.0 + i / 26.0
        trend = math.sin(phase) * 20 + 0.02 * i
        wave = math.sin(i / 5.0 + seed) * 8 + math.sin(i / 13.0) * 6
        o = base + pip * Decimal(str(trend))
        c = o + pip * Decimal(str(wave))
        h = max(o, c) + pip * Decimal(str(3 + abs(wave) / 4))
        l = min(o, c) - pip * Decimal(str(3 + abs(wave) / 4))
        rows.append(
            {
                "time_utc": ts,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "tick_volume": 100 + (i * 7) % 500,
                "spread": 12 + (i % 6),
                "real_volume": 0,
                "is_closed": True,
            }
        )
    return rows


def mock_spec(symbol: str) -> SymbolSpec:
    pip = PIPS.get(symbol, Decimal("0.0001"))
    return SymbolSpec(
        canonical=symbol,
        broker_symbol=symbol,
        digits=3 if symbol == "USDJPY" else 5,
        point=pip / Decimal("10"),
        contract_size=Decimal("100000"),
        min_lot=Decimal("0.01"),
        max_lot=Decimal("100"),
        lot_step=Decimal("0.01"),
        tick_size=pip / Decimal("10"),
        trade_mode="SYMBOL_TRADE_MODE_FULL",
        commission_per_lot=Decimal("3.5"),
        currency_base=symbol[:3],
        currency_profit=symbol[3:],
        source="MOCK",
    )


def mock_quote(symbol: str, last_close: Decimal, spec: SymbolSpec) -> PriceQuote:
    spread = Decimal("12") * spec.point
    return PriceQuote(
        symbol=symbol,
        bid=last_close,
        ask=last_close + spread,
        spread_points=Decimal("12"),
        point=spec.point,
        timestamp_utc=datetime.now(UTC),
        stale=False,
        source="MOCK",
        retrieved_at_utc=datetime.now(UTC),
    )


def mock_account(balance: Decimal = Decimal("10000")) -> AccountInfo:
    return AccountInfo(
        login="MOCK-DEMO",
        server="MOCK",
        currency="USD",
        balance=balance,
        equity=balance,
        margin=Decimal("0"),
        free_margin=balance,
        leverage=100,
        is_demo=True,
        source="MOCK",
        retrieved_at_utc=datetime.now(UTC),
    )
