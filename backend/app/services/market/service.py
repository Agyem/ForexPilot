from __future__ import annotations

from datetime import datetime

from app.core.config import Settings, get_settings
from app.core.enums import Timeframe
from app.core.errors import MarketDataError
from app.core.logging import get_logger
from app.core.time import utc_now
from app.schemas.market import AccountInfo, MarketSnapshot, SymbolSpec
from app.services.market.mock import deterministic_mock_candles, mock_account, mock_quote, mock_spec
from app.services.market.mt5_client import MT5Client
from app.services.market.validation import validate_candles

logger = get_logger(__name__)


class MarketDataService:
    """Provides validated market snapshots. Never substitutes data silently."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: MT5Client | None = None,
        *,
        use_mock: bool | None = None,
    ):
        self.settings = settings or get_settings()
        self.client = client or MT5Client(self.settings)
        self._init_error: str | None = None
        if use_mock is None:
            connected = self.client.initialize()
            use_mock = not connected
            if not connected:
                self._init_error = getattr(self.client, "_last_error", None) or "MT5 initialize failed"
        self.use_mock = bool(use_mock)
        self._specs: dict[str, SymbolSpec] = {}
        self._symbols: dict[str, str] = {}
        if not self.use_mock:
            self._discover_all()

    @property
    def source(self) -> str:
        return "MOCK" if self.use_mock else "MT5"

    def connection_status(self) -> dict:
        status = {
            "source": self.source,
            "use_mock": self.use_mock,
            "mt5_connected": self.client.connected,
            "init_error": self._init_error,
            "symbol_map": dict(self._symbols),
            "configured_symbols": list(self.settings.symbols),
        }
        if not self.use_mock:
            try:
                acc = self.account()
                status["account"] = {
                    "login_masked": ("*" * max(0, len(acc.login) - 3)) + acc.login[-3:] if acc.login else "",
                    "server": acc.server,
                    "currency": acc.currency,
                    "balance": str(acc.balance),
                    "equity": str(acc.equity),
                    "margin": str(acc.margin),
                    "free_margin": str(acc.free_margin),
                    "leverage": acc.leverage,
                    "is_demo": acc.is_demo,
                }
            except Exception as exc:
                status["account_error"] = str(exc)
            try:
                info = self.client._mt5.terminal_info() if self.client._mt5 else None
                if info is not None:
                    status["terminal"] = {
                        "name": getattr(info, "name", None),
                        "company": getattr(info, "company", None),
                        "connected": bool(getattr(info, "connected", False)),
                        "trade_allowed": bool(getattr(info, "trade_allowed", False)),
                        "build": getattr(info, "build", None),
                    }
            except Exception as exc:
                status["terminal_error"] = str(exc)
        return status

    def _discover_all(self) -> None:
        for canonical in self.settings.symbols:
            try:
                broker = self.client.resolve_symbol(canonical)
                self._symbols[canonical] = broker
                self._specs[canonical] = self.client.symbol_spec(broker, canonical)
            except Exception as exc:
                logger.error("symbol discovery failed", extra={"symbol": canonical, "error": str(exc)})

    def account(self) -> AccountInfo:
        if self.use_mock:
            return mock_account(self.settings.paper_initial_balance)
        return self.client.get_account_info()

    def spec(self, symbol: str) -> SymbolSpec:
        if self.use_mock:
            return mock_spec(symbol)
        if symbol not in self._specs:
            # attempt lazy resolution
            if not self.use_mock and symbol in self.settings.symbols:
                broker = self.client.resolve_symbol(symbol)
                self._symbols[symbol] = broker
                self._specs[symbol] = self.client.symbol_spec(broker, symbol)
                return self._specs[symbol]
            raise MarketDataError(f"No spec available for {symbol}")
        return self._specs[symbol]

    def snapshot(
        self,
        symbol: str,
        timeframes: list[Timeframe] | None = None,
        count: int = 300,
        *,
        now: datetime | None = None,
    ) -> MarketSnapshot:
        now = now or utc_now()
        tfs = timeframes or [Timeframe(t) for t in self.settings.timeframes]
        snapshot = MarketSnapshot(symbol=symbol)
        try:
            spec = self.spec(symbol)
            series_map = {}
            last_close = None
            for tf in tfs:
                if self.use_mock:
                    raw = deterministic_mock_candles(symbol, tf, count)
                    series = validate_candles(
                        symbol, tf, raw, source="MOCK", retrieved_at_utc=now,
                        allow_incomplete=False, max_staleness_seconds=self.settings.stale_data_seconds,
                    )
                else:
                    broker_symbol = self._symbols.get(symbol, symbol)
                    series = self.client.get_candles(symbol, broker_symbol, tf, count)
                series_map[tf] = series
                if tf == tfs[0] and series.candles:
                    last_close = series.candles[-1].close
            if last_close is None:
                raise MarketDataError(f"no candle close available for {symbol}")
            snapshot.candles = series_map
            if self.use_mock:
                snapshot.quote = mock_quote(symbol, last_close, spec)
                snapshot.quote.retrieved_at_utc = now
                snapshot.quote.timestamp_utc = now
            else:
                broker_symbol = self._symbols.get(symbol, symbol)
                snapshot.quote = self.client.get_quote(symbol, broker_symbol, spec)
            if snapshot.quote and snapshot.quote.spread_points > self.settings.max_spread_points:
                snapshot.error = (
                    f"spread {snapshot.quote.spread_points} exceeds limit {self.settings.max_spread_points}"
                )
            if snapshot.quote and snapshot.quote.stale:
                snapshot.error = (snapshot.error + "; " if snapshot.error else "") + "stale quote"
        except Exception as exc:
            logger.error("snapshot failed", extra={"symbol": symbol, "error": str(exc)})
            snapshot.error = str(exc)
        return snapshot

    def snapshots(self, count: int = 300) -> list[MarketSnapshot]:
        out: list[MarketSnapshot] = []
        for symbol in self.settings.symbols:
            out.append(self.snapshot(symbol, count=count))
        return out
