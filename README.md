# ForexPilot — Autonomous Forex Intelligence Engine (Foundations)

Modular autonomous Forex trading intelligence system for **paper/demo trading only**.  
It monitors configured FX pairs via MetaTrader5 (read/market-data mode), evaluates opportunities, applies independent risk controls, simulates execution, logs every decision, and exposes status via FastAPI.

> **Safety:** `TRADING_MODE=PAPER` and `LIVE_TRADING_ENABLED=false` are enforced defaults. No real order submission is implemented/enabled.

## Confirmed configuration (defaults)
- Market: Forex
- Pairs: EURUSD, GBPUSD, USDJPY, USDCHF, AUDUSD, NZDUSD, USDCAD
- Timeframes: M15, H1, H4
- Risk per trade: 0.5% of equity (`0.005`)
- Max daily loss: 2% of starting daily equity (`0.02`)
- Trading style: selective / high-quality only (`WAIT` is valid)
- Backend: Python + FastAPI
- DB: PostgreSQL (SQLite supported for local dev/tests)
- Background: Redis + Celery (scaffolded; core loop runnable without Celery)
- Notifications: Telegram
- Frontend: Next.js + TypeScript (minimal dashboard scaffold)

## Repository layout
- `backend/` — FastAPI app, trading engine, tests
- `frontend/` — Next.js dashboard scaffold
- `docs/` — architecture/ops notes

## Quick start (local, safe paper mode)
### 1) Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# edit .env if needed (keep LIVE_TRADING_ENABLED=false)
uvicorn app.main:app --reload
```

API: `http://localhost:8000` (docs at `/docs`)

### 2) Run tests
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pytest -q
```

### 3) Frontend (scaffold)
```powershell
cd frontend
npm install
npm run dev
```

## MT5 notes
- The MT5 adapter uses the official `MetaTrader5` Python package when available on Windows.
- It is **read-only** (market data/account info). Order placement methods raise/deny in this project configuration.
- If MT5 is not installed or terminal is not running, the system uses the safe fallback/mock data provider in tests and can be run in offline mode.

## What is implemented (foundation)
- MT5 market-data adapter (read-only) with symbol discovery, candle validation, stale-data checks
- Indicator/regime/strategy engines (trend continuation + range reversal)
- ML evaluation module with abstain-safe behavior (baseline model + walk-forward utilities)
- AI evaluator interface with strict structured output validation and timeout/failure fallback
- Independent risk authority (0.5% risk, 2% daily loss lockout, exposure/correlation checks)
- Paper execution engine (spread/commission/slippage model, SL/TP, position tracking)
- Decision/audit logging models and API endpoints
- Telegram notification/command scaffold (admin-gated)
- Automated tests for core safety/logic

## Known limitations
- Not connected to a real broker account in this workspace; MT5 live terminal validation requires a local MT5 demo terminal.
- Celery/Redis orchestration is scaffolded but the autonomous cycle can also run via a local scheduler/script.
- ML model is a baseline/research scaffold; it abstains when data is insufficient and is not claimed profitable.
- Frontend is a minimal operational dashboard scaffold, not a full production UI.
- No live trading. No real order submission.

## Evidence real order submission is disabled
- `LIVE_TRADING_ENABLED=false` default and hard-checked in config/risk/execution.
- `MT5ExecutionAdapter.place_order()` raises `LiveTradingDisabledError`.
- Paper broker is the only execution backend wired by default.
- Tests assert live trading cannot be enabled via execution path.
