# ForexPilot Implementation Plan (initial)

## Repo inspection
- Workspace was empty (`C:\Users\PC\New folder`) with no existing source code.
- No existing functionality to preserve; project scaffold created from scratch.

## Architecture (modular)
- `app/services/market/`: MT5 read-only adapter, symbol resolution, candle validation, market snapshots.
- `app/services/intelligence/`: indicators, regime classification, session/spread/exposure analysis.
- `app/services/strategies/`: trend continuation + range reversal (signal-only, no execution).
- `app/services/ml/`: feature building, walk-forward training/evaluation, abstain-safe predictor.
- `app/services/ai/`: structured context evaluator with schema validation and fail-safe WAIT.
- `app/services/risk/`: independent risk authority (sizing, daily loss, correlation, lockouts).
- `app/services/execution/`: broker-independent interface + paper broker + MT5 read-only execution stub.
- `app/services/portfolio/`: position monitoring, SL/TP/trailing/expiry, reconciliation.
- `app/services/notifications/`: Telegram client/command handlers.
- `app/api/v1/`: REST endpoints.
- `app/db/models`: auditable decision lifecycle, candles, signals, orders, positions, trades, bot/risk state.

## Milestones
### Milestone A (market data foundation)
- Config/env, logging, DB base.
- MT5 client adapter (read-only), symbol mapping, candle fetch/validation/storage schema.
- Tests: connection failure handling, candle validation/dedupe/incomplete exclusion.

### Milestone B (intelligence/strategies)
- Indicator calculations (EMA/RSI/MACD/ADX/ATR).
- Regime classifier, session/spread/exposure checks.
- Trend continuation + range reversal strategies with structured signals.
- Tests: indicators, regime, strategy decisions, MTF alignment.

### Milestone C (ML + AI)
- Feature extraction/versioning, baseline RF/GB interface, walk-forward split utility.
- Abstain on insufficient data / model unavailable.
- AI evaluator with strict JSON schema validation, timeout handling, WAIT fallback.
- Tests: ML abstain/failure, AI invalid output/timeout.

### Milestone D (ranking + risk)
- Opportunity scanner/ranker across 7 pairs with configurable thresholds.
- Independent risk engine: 0.5% risk, 2% daily loss (start-of-day equity, realized+floating+costs), margin/lot/stop validation, correlation/exposure, circuit breaker/manual reset.
- Tests: sizing, daily loss lockout, correlated exposure rejection, spread rejection.

### Milestone E (paper execution + position management)
- Paper broker simulation (bid/ask fill, spread/commission/slippage, SL/TP).
- Position monitor/reconciliation/restart-safe state updates.
- Tests: execution, SL/TP, duplicate prevention, restart recovery.

### Milestone F (API + Telegram + dashboard)
- FastAPI endpoints for market/intelligence/risk/portfolio/bot control.
- Auth for control endpoints.
- Telegram command/notification scaffold.
- Minimal Next.js dashboard scaffold consuming API.
- Tests: API smoke/auth/control behavior.

## Safety invariants
- `TRADING_MODE=PAPER` only by default.
- `LIVE_TRADING_ENABLED=false` hard default; real order path disabled.
- Risk engine is sole authority for trade approval.
- AI/ML failures degrade to WAIT/no-trade.
- All decisions logged with unique decision IDs.
