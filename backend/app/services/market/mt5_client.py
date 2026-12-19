from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

from app.core.config import Settings, get_settings
from app.core.enums import Timeframe
from app.core.errors import DataValidationError, LiveTradingDisabledError, MT5ConnectionError, StaleDataError
from app.core.logging import get_logger
from app.schemas.market import AccountInfo, CandleSeries, PriceQuote, SymbolSpec
from app.services.market.validation import expected_gap_minutes, tf_from_mt5, validate_candles

logger = get_logger(__name__)


class MT5Like(Protocol):
    def initialize(self, **kwargs: Any) -> bool: ...
    def shutdown(self) -> None: ...
    def terminal_info(self) -> Any: ...
    def account_info(self) -> Any: ...
    def symbols_get(self, pattern: str = "") -> Any: ...
    def symbol_info(self, symbol: str) -> Any: ...
    def symbol_info_tick(self, symbol: str) -> Any: ...
    def copy_rates_range(self, symbol: str, timeframe: int, date_from: datetime, date_to: datetime) -> Any: ...


def _safe_dec(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    if value is None:
        return default
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except Exception:
        return default


class MT5Client:
    """Read-only MetaTrader5 adapter.

    Market data access only. Order submission is intentionally not implemented.
    """

    # MetaTrader5 timeframe constants (stable): M15=15, H1=16385, H4=16388.
    TF_MAP: dict[Timeframe, int] = {
        Timeframe.M15: 15,
        Timeframe.H1: 16385,
        Timeframe.H4: 16388,
    }

    def __init__(self, settings: Settings | None = None, mt5_module: Any | None = None):
        self.settings = settings or get_settings()
        self._mt5 = mt5_module
        self._initialized = False
        self._last_error: str | None = None

    @property
    def connected(self) -> bool:
        return self._initialized and self._mt5 is not None

    def _module(self) -> Any:
        if self._mt5 is not None:
            return self._mt5
        try:
            import MetaTrader5 as mt5  # type: ignore

            self._mt5 = mt5
            return mt5
        except ImportError as exc:
            raise MT5ConnectionError(
                "MetaTrader5 package is not available. Install it on Windows or use a test/mock adapter."
            ) from exc

    def _last_mt5_error(self) -> str:
        try:
            mt5 = self._module()
            err = mt5.last_error()
            return str(err)
        except Exception:
            return self._last_error or "unknown MT5 error"

    def initialize(self) -> bool:
        """Initialize connection safely. Returns True on success, False on failure."""
        if self.connected:
            if self.validate_connection():
                return True
            self._initialized = False
        try:
            mt5 = self._module()
            kwargs: dict[str, Any] = {}
            if self.settings.mt5_terminal_path:
                kwargs["path"] = self.settings.mt5_terminal_path
            if self.settings.mt5_login:
                kwargs["login"] = int(self.settings.mt5_login)
            if self.settings.mt5_password:
                kwargs["password"] = self.settings.mt5_password
            if self.settings.mt5_server:
                kwargs["server"] = self.settings.mt5_server
            if self.settings.mt5_timeout_ms:
                kwargs["timeout"] = self.settings.mt5_timeout_ms

            ok = bool(mt5.initialize(**kwargs))
            if not ok:
                self._last_error = self._last_mt5_error()
                logger.error("MT5 initialize failed", extra={"error": self._last_error})
                return False
            self._initialized = True
            if not self.validate_connection():
                self._initialized = False
                return False
            logger.info("MT5 initialized")
            return True
        except Exception as exc:
            self._last_error = str(exc)
            logger.error("MT5 initialize exception", extra={"error": str(exc)})
            return False

    def shutdown(self) -> None:
        if self._initialized and self._mt5 is not None:
            try:
                self._mt5.shutdown()
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("MT5 shutdown error", extra={"error": str(exc)})
        self._initialized = False

    def validate_connection(self) -> bool:
        if self._mt5 is None:
            return False
        try:
            info = self._mt5.terminal_info()
            if info is None:
                return False
            connected = bool(getattr(info, "connected", False))
            trade_allowed = bool(getattr(info, "trade_allowed", False))
            if not connected:
                self._last_error = "terminal not connected"
            # trade_allowed is noted for diagnostics; we never place orders.
            return connected
        except Exception as exc:
            self._last_error = str(exc)
            return False

    def reconnect(self) -> bool:
        self.shutdown()
        return self.initialize()

    def _ensure(self) -> Any:
        if not self.connected or not self.validate_connection():
            if not self.reconnect():
                raise MT5ConnectionError(self._last_error or "MT5 unavailable")
        return self._mt5

    def get_account_info(self) -> AccountInfo:
        mt5 = self._ensure()
        try:
            acc = mt5.account_info()
            if acc is None:
                raise MT5ConnectionError(f"account_info unavailable: {self._last_mt5_error()}")
            return AccountInfo(
                login=str(getattr(acc, "login", "")),
                server=str(getattr(acc, "server", "")),
                currency=str(getattr(acc, "currency", "USD")),
                balance=_safe_dec(getattr(acc, "balance", 0)),
                equity=_safe_dec(getattr(acc, "equity", 0)),
                margin=_safe_dec(getattr(acc, "margin", 0)),
                free_margin=_safe_dec(getattr(acc, "margin_free", 0)),
                leverage=int(getattr(acc, "leverage", 1) or 1),
                is_demo=bool(getattr(acc, "trade_mode", 0) == 0),
                source="MT5",
                retrieved_at_utc=datetime.now(UTC),
            )
        except MT5ConnectionError:
            raise
        except Exception as exc:
            raise MT5ConnectionError(f"account_info failed: {exc}") from exc

    def discover_symbols(self, canonical: str) -> list[str]:
        """Discover broker symbol variants for a canonical name.

        Handles common suffixes/prefixes without assuming broker naming.
        """
        mt5 = self._ensure()
        try:
            found = mt5.symbols_get()
            names = [str(getattr(s, "name", "")) for s in (found or [])]
            candidates: list[str] = []
            upper = [n.upper() for n in names]
            if canonical.upper() in upper:
                candidates.append(names[upper.index(canonical.upper())])
            for name in names:
                n = name.upper()
                if n.startswith(canonical.upper()) and len(n) > len(canonical):
                    suffix = n[len(canonical) :]
                    if suffix.isalnum() and len(suffix) <= 6:
                        candidates.append(name)
                if n.endswith(canonical.upper()) and len(n) > len(canonical):
                    prefix = n[: -len(canonical)]
                    if prefix.isalnum() and len(prefix) <= 6:
                        candidates.append(name)
            # Preserve order, remove duplicates
            seen: set[str] = set()
            out: list[str] = []
            for c in candidates:
                if c not in seen:
                    seen.add(c)
                    out.append(c)
            return out
        except Exception as exc:
            raise MT5ConnectionError(f"symbol discovery failed: {exc}") from exc

    def resolve_symbol(self, canonical: str, preferred: str | None = None) -> str:
        variants = self.discover_symbols(canonical)
        if preferred and preferred in variants:
            return preferred
        if preferred:
            return preferred
        if canonical in variants:
            return canonical
        if variants:
            return variants[0]
        raise DataValidationError(f"No broker symbol variant found for canonical {canonical}")

    def symbol_spec(self, broker_symbol: str, canonical: str) -> SymbolSpec:
        mt5 = self._ensure()
        try:
            info = mt5.symbol_info(broker_symbol)
            if info is None:
                raise DataValidationError(f"symbol_info unavailable: {broker_symbol}")
            digits = int(getattr(info, "digits", 5))
            point = _safe_dec(getattr(info, "point", Decimal("0.00001")), Decimal("0.00001"))
            if point <= 0:
                point = Decimal("1").scaleb(-digits)
            return SymbolSpec(
                canonical=canonical,
                broker_symbol=broker_symbol,
                digits=digits,
                point=point,
                contract_size=_safe_dec(getattr(info, "trade_contract_size", 100000), Decimal("100000")),
                min_lot=_safe_dec(getattr(info, "volume_min", 0.01), Decimal("0.01")),
                max_lot=_safe_dec(getattr(info, "volume_max", 100), Decimal("100")),
                lot_step=_safe_dec(getattr(info, "volume_step", 0.01), Decimal("0.01")),
                tick_size=_safe_dec(getattr(info, "tick_size", point), point),
                trade_mode=str(getattr(info, "trade_mode", "")),
                swap_long=_safe_dec(getattr(info, "swap_long", 0)),
                swap_short=_safe_dec(getattr(info, "swap_short", 0)),
                commission_per_lot=self.settings.paper_commission_per_lot,
                currency_base=str(getattr(info, "currency_base", canonical[:3])),
                currency_profit=str(getattr(info, "currency_profit", canonical[3:])),
                source="MT5",
            )
        except DataValidationError:
            raise
        except Exception as exc:
            raise DataValidationError(f"symbol_spec failed for {broker_symbol}: {exc}") from exc

    def get_quote(self, canonical: str, broker_symbol: str, spec: SymbolSpec) -> PriceQuote:
        mt5 = self._ensure()
        try:
            tick = mt5.symbol_info_tick(broker_symbol)
            if tick is None:
                raise DataValidationError(f"tick unavailable for {broker_symbol}")
            bid = _safe_dec(getattr(tick, "bid", 0))
            ask = _safe_dec(getattr(tick, "ask", 0))
            if bid <= 0 or ask <= 0 or ask < bid:
                raise DataValidationError(f"invalid bid/ask for {broker_symbol}: bid={bid} ask={ask}")
            ts_val = getattr(tick, "time", None)
            ts = datetime.fromtimestamp(float(ts_val), UTC) if ts_val else datetime.now(UTC)
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=UTC)
            ts = ts.astimezone(UTC)
            spread_points = (ask - bid) / spec.point if spec.point > 0 else Decimal("0")
            stale = (datetime.now(UTC) - ts).total_seconds() > self.settings.stale_data_seconds
            return PriceQuote(
                symbol=canonical,
                bid=bid,
                ask=ask,
                spread_points=spread_points,
                point=spec.point,
                timestamp_utc=ts,
                stale=stale,
                source="MT5",
                retrieved_at_utc=datetime.now(UTC),
            )
        except DataValidationError:
            raise
        except Exception as exc:
            raise DataValidationError(f"quote failed for {broker_symbol}: {exc}") from exc

    def get_candles(
        self,
        canonical: str,
        broker_symbol: str,
        timeframe: Timeframe,
        count: int = 500,
    ) -> CandleSeries:
        mt5 = self._ensure()
        tf_value = self.TF_MAP[timeframe]
        try:
            now = datetime.now(UTC)
            duration = timedelta(minutes=expected_gap_minutes(timeframe) * (count + 5))
            rates = mt5.copy_rates_range(broker_symbol, tf_value, now - duration, now)
            if rates is None or len(rates) == 0:
                # Fallback: some terminals return an empty range even when pos-based bars exist.
                rates = mt5.copy_rates_from_pos(broker_symbol, tf_value, 0, count + 5)
            if rates is None or len(rates) == 0:
                raise DataValidationError(
                    f"candle retrieval returned None for {broker_symbol} {timeframe}: {self._last_mt5_error()}"
                )
            raw: list[dict] = []
            for r in rates:
                # MT5 returns numpy records/structs; support both.
                if isinstance(r, dict):
                    d = dict(r)
                else:
                    names = getattr(getattr(r, "dtype", None), "names", None)
                    if names:
                        d = {name: (r[name].item() if hasattr(r[name], "item") else r[name]) for name in names}
                    else:
                        d = {k: getattr(r, k) for k in ("time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume") if hasattr(r, k)}
                raw.append(
                    {
                        "time_utc": d.get("time") or d.get("time_utc"),
                        "open": d.get("open"),
                        "high": d.get("high"),
                        "low": d.get("low"),
                        "close": d.get("close"),
                        "tick_volume": d.get("tick_volume", 0),
                        "spread": d.get("spread", 0),
                        "real_volume": d.get("real_volume", 0),
                        # MT5 returns the last (in-progress) bar; exclude from strategies.
                        "is_closed": True,
                    }
                )
            series = validate_candles(
                canonical,
                timeframe,
                raw,
                source="MT5",
                retrieved_at_utc=now,
                allow_incomplete=False,
                # Staleness is reported by the service/quote checks; candle structure is still fully validated.
                max_staleness_seconds=None,
            )
            # Exclude the newest candle if it is not actually closed (MT5 convention).
            last_ts = series.candles[-1].time_utc
            if (now - last_ts).total_seconds() < expected_gap_minutes(timeframe) * 60:
                closed = series.candles[:-1]
                if not closed:
                    raise DataValidationError(f"only incomplete candle available for {canonical} {timeframe}")
                object.__setattr__(series, "candles", closed)
                object.__setattr__(series, "incomplete_excluded", series.incomplete_excluded + 1)
            return series
        except (DataValidationError, StaleDataError):
            raise
        except Exception as exc:
            raise DataValidationError(f"candle retrieval failed for {broker_symbol} {timeframe}: {exc}") from exc

    def place_order(self, *args: Any, **kwargs: Any) -> None:
        raise LiveTradingDisabledError(
            "Live order submission is disabled. ForexPilot uses PAPER execution only."
        )
