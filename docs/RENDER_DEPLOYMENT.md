# GitHub + Render deployment guide

This project is designed to be deployed safely in **PAPER mode only**.

## Important limitation before deploying

Render runs on Linux and does **not** have your Windows MT5 terminal installed.

Therefore:

- On Render, the backend will usually fall back to deterministic **mock/test data**.
- The dashboard clearly shows `REAL MT5 DATA` or `MOCK / TEST DATA`.
- Real MT5 demo connection remains a local Windows feature.
- Real order submission remains disabled everywhere.

Do not expect live MT5 prices on Render unless you separately provide a market-data service that is not part of this paper/demo build.

---

## 1. Push to GitHub

The repository root is the `C:\Users\PC\New folder` directory.

From PowerShell:

```powershell
cd "C:\Users\PC\New folder"
git init
git add .
git commit -m "Initial ForexPilot paper trading foundation"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPOSITORY>.git
git push -u origin main
```

Replace `<YOUR_USERNAME>` and `<YOUR_REPOSITORY>` with your GitHub details.

Secrets are ignored by `.gitignore`:

- `backend/.env`
- `frontend/.env.local`
- `*.db`
- `.venv/`
- `node_modules/`
- `.next/`

Only `.env.example` files are committed.

---

## 2. Deploy to Render with Blueprint

The repository includes `render.yaml`.

1. Log in to Render.
2. Click **New +** → **Blueprint**.
3. Connect your GitHub account.
4. Select the ForexPilot repository.
5. Render will detect:
   - `forexpilot-api` — FastAPI backend
   - `forexpilot-dashboard` — Next.js frontend
   - `forexpilot-db` — PostgreSQL database
6. Fill in the required environment variables when prompted.

### Backend environment variables

| Key | Value |
|---|---|
| `API_KEY` | Your API key |
| `ADMIN_API_KEY` | A separate admin key; never put this in the frontend |
| `CORS_ALLOW_ORIGINS` | Your frontend URL, e.g. `https://forexpilot-dashboard.onrender.com` |

Include `http://localhost:3000` and `http://127.0.0.1:3000` in `CORS_ALLOW_ORIGINS` if you still want local frontend access.

### Frontend environment variables

| Key | Value |
|---|---|
| `NEXT_PUBLIC_API_BASE` | Set automatically from `forexpilot-api` via `fromService` |
| `NEXT_PUBLIC_API_KEY` | Same value as backend `API_KEY` |

`NEXT_PUBLIC_API_KEY` is browser-visible by design. Use a demo-only key and never use `ADMIN_API_KEY` here.

---

## 3. Verify deployment

The Blueprint was deployed in workspace **ForexPilot** with these live URLs:

| Service | URL |
|---|---|
| Backend API | `https://forexpilot-api-ml2o.onrender.com` |
| Dashboard | `https://forexpilot-dashboard.onrender.com` |

Render adds a suffix to service URLs when the plain name is already taken. `render.yaml` uses
`fromService` so `NEXT_PUBLIC_API_BASE` always follows the real backend URL automatically.

After Render finishes deploying:

```text
GET https://forexpilot-api-ml2o.onrender.com/health
```

Expected:

```json
{"status":"ok","mode":"PAPER","live_trading_enabled":"false"}
```

Open the frontend URL and check:

- Safe mode: **Paper trading**
- Real trading: **OFF**
- Data source badge: `REAL MT5 DATA` or `MOCK / TEST DATA`
- Connection errors and stale prices are displayed clearly
- “What is the bot doing?” button opens the explanation panel

---

## 4. Safety rules

Keep these unchanged:

```env
TRADING_MODE=PAPER
LIVE_TRADING_ENABLED=false
AI_ENABLED=false
```

The application also rejects unsafe config values at startup, and MT5 order submission raises `LiveTradingDisabledError`.

---

## 5. Local Windows MT5 mode

For real MT5 demo market data, run locally on the Windows PC with MT5 installed:

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

```powershell
cd frontend
cmd /c npm run dev
```

Then open `http://127.0.0.1:3000`.

Local MT5 docs: `docs/MT5_DEMO_SETUP.md`
