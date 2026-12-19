"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";
const API_KEY = process.env.NEXT_PUBLIC_API_KEY ?? "";

async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "X-API-Key": API_KEY },
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}: ${await res.text()}`);
  return res.json();
}

type AnyObj = Record<string, any>;

function fmt(v: any, fallback = "—") {
  if (v === null || v === undefined || v === "") return fallback;
  return String(v);
}

function fmtNum(v: any, digits = 2) {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (Number.isNaN(n)) return String(v);
  return n.toLocaleString(undefined, { maximumFractionDigits: digits });
}

function shortId(v: any) {
  const s = fmt(v, "");
  return s.length > 10 ? `…${s.slice(-8)}` : s || "—";
}

function statusBadge(kind: "good" | "warn" | "bad" | "info", text: string) {
  return <span className={`badge ${kind}`}>{text}</span>;
}

export default function Dashboard() {
  const [data, setData] = useState<AnyObj>({});
  const [error, setError] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [signalResult, setSignalResult] = useState<AnyObj | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string>("");
  const [showGuide, setShowGuide] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [overview, status, regimes, decisions, positions, risk, history] = await Promise.all([
        apiGet<AnyObj>("/api/v1/market/overview"),
        apiGet<AnyObj>("/api/v1/bot/status"),
        apiGet<AnyObj>("/api/v1/market/regimes"),
        apiGet<AnyObj>("/api/v1/intelligence/decisions?limit=10"),
        apiGet<AnyObj>("/api/v1/portfolio/positions"),
        apiGet<AnyObj>("/api/v1/risk/status"),
        apiGet<AnyObj>("/api/v1/portfolio/history?limit=10"),
      ]);
      setData({ overview, status, regimes, decisions, positions, risk, history });
      setLastUpdated(new Date().toLocaleString());
    } catch (e: any) {
      setError(e?.message ?? String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (!showGuide) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setShowGuide(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [showGuide]);

  const runAnalysis = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await apiGet<AnyObj>("/api/v1/intelligence/signals");
      setSignalResult(res);
      await load();
    } catch (e: any) {
      setError(e?.message ?? String(e));
    } finally {
      setLoading(false);
    }
  };

  const overview = data.overview;
  const status = data.status;
  const regimes = data.regimes;
  const decisions = data.decisions;
  const positions = data.positions;
  const risk = data.risk;
  const history = data.history;
  const conn = overview?.connection;
  const account = conn?.account;
  const terminal = conn?.terminal;

  const mt5Connected = !!conn?.mt5_connected;
  const botState = fmt(status?.state, "Unknown");
  const isPaper = String(risk?.trading_mode ?? "PAPER").toUpperCase() === "PAPER";
  const liveEnabled = !!risk?.live_trading_enabled;
  const staleCount = (overview?.symbols ?? []).filter((s: AnyObj) => s?.stale).length;
  const usableCount = (overview?.symbols ?? []).filter((s: AnyObj) => s?.usable).length;

  const summaryMessage = useMemo(() => {
    if (!mt5Connected) return "MT5 is not connected yet. The system may use mock/test data until MT5 is connected.";
    if (staleCount > 0) return "MT5 is connected, but prices are marked as stale right now. This is normal when the market is closed. ForexPilot will safely wait.";
    return "MT5 is connected and market data looks fresh.";
  }, [mt5Connected, staleCount]);

  const openCount = Array.isArray(positions?.open) ? positions.open.length : Number(risk?.open_positions ?? 0);
  const lastDecision = (decisions?.decisions ?? [])[0] as AnyObj | undefined;
  const lastDecisionReason = lastDecision
    ? (lastDecision.rejection_reasons ?? []).join("; ") || lastDecision.exit_reason || "—"
    : "";

  const activityLines: string[] = [];
  if (botState === "RUNNING") {
    activityLines.push(`I am running and have completed ${fmt(status?.cycles, "0")} market check cycle(s).`);
  } else {
    activityLines.push(`I am currently ${botState.toLowerCase()}, so I am not starting new paper trades.`);
  }
  if (!mt5Connected) {
    activityLines.push("I cannot see your MT5 terminal right now. The dashboard clearly shows whether any data is mock/test data.");
  } else if (staleCount > 0) {
    activityLines.push(`I can see MT5, but ${staleCount} pair(s) have old prices, so I am waiting instead of trading on stale data.`);
  } else {
    activityLines.push("I can see MT5 and the prices look fresh enough to analyze.");
  }
  if (risk?.locked) {
    activityLines.push(`Risk protection is locked: ${fmt(risk.lock_reason, "a safety limit was reached")}. I will wait for a manual reset.`);
  } else {
    activityLines.push("Risk protection is active, so every paper trade must pass the risk checks first.");
  }
  if (openCount > 0) {
    activityLines.push(`I am watching ${openCount} open paper position(s) for exit rules such as stop-loss or take-profit.`);
  } else {
    activityLines.push("I have no open paper positions right now. That is normal when there is no safe setup.");
  }
  activityLines.push(
    lastDecision
      ? `My most recent decision for ${fmt(lastDecision.symbol)} was ${fmt(lastDecision.status)} / ${fmt(lastDecision.direction)}. Reason: ${friendlyReason(lastDecisionReason)}`
      : "No decisions have been logged yet. Click “Check market now (paper)” to run a market check."
  );

  return (
    <main>
      <section className="hero">
        <div className="brand">
          <div className="logo">F</div>
          <div>
            <p className="eyebrow">Beginner-friendly trading dashboard</p>
            <h1>ForexPilot</h1>
            <p className="subtitle">
              A simple view of your trading assistant. It watches the market, checks for safe opportunities,
              and uses <strong>paper trading only</strong> (no real money). 
            </p>
          </div>
        </div>
        <div className="hero-actions">
          <button className="btn btn-secondary" onClick={load} disabled={loading}>
            {loading ? "Refreshing..." : "Refresh"}
          </button>
          <button className="btn btn-secondary" onClick={() => setShowGuide(true)} type="button">
            What is the bot doing?
          </button>
          <button className="btn btn-primary" onClick={runAnalysis} disabled={loading}>
            {loading ? "Working..." : "Check market now (paper)"}
          </button>
        </div>
      </section>

      <div className="status-strip">
        <div className="pill"><span className={`dot ${isPaper && !liveEnabled ? "green" : "red"}`} />Safe mode: {isPaper ? "Paper trading" : fmt(risk?.trading_mode)}</div>
        <div className="pill"><span className={`dot ${mt5Connected ? "green" : "amber"}`} />MT5: {mt5Connected ? "Connected (read-only)" : "Not connected"}</div>
        <div className="pill"><span className={`dot ${botState === "RUNNING" ? "green" : botState === "PAUSED" ? "amber" : "red"}`} />Bot: {botState}</div>
        <div className="pill"><span className="dot" />Last updated: {lastUpdated || "—"}</div>
      </div>

      {error && (
        <div className="callout danger" style={{ marginBottom: 16 }}>
          <strong>Something went wrong.</strong> {error}
          <div className="small" style={{ marginTop: 6 }}>Tip: make sure the backend is running and the API key is correct.</div>
        </div>
      )}

      <div className="grid">
        <section className="card span-4">
          <h2>Safety status</h2>
          <p className="card-sub">The most important safety checks.</p>
          <div className="metric">
            <div className="metric-label">Real trading</div>
            <div className="metric-value small">{liveEnabled ? "ENABLED (unsafe)" : "OFF"}</div>
            <div className="metric-note">{liveEnabled ? "Real trading should stay off." : "Good. No real orders can be placed."}</div>
          </div>
          <div className="metric">
            <div className="metric-label">Trading mode</div>
            <div className="metric-value small">{isPaper ? "Paper mode" : fmt(risk?.trading_mode)}</div>
            <div className="metric-note">Paper mode means practice/simulated trading only.</div>
          </div>
          <div className="metric">
            <div className="metric-label">Risk protection</div>
            <div className="metric-value small">{risk?.locked ? "Locked" : "Active"}</div>
            <div className="metric-note">{risk?.locked ? fmt(risk?.lock_reason, "Trading is locked for safety.") : "Risk limits are being checked before any paper trade."}</div>
          </div>
        </section>

        <section className="card span-4">
          <h2>MT5 connection</h2>
          <p className="card-sub">Connection to your MetaTrader 5 demo terminal (read-only).</p>
          <div style={{ marginBottom: 14 }}>
            {mt5Connected ? statusBadge("good", "Connected") : statusBadge("warn", "Not connected")}
            <span style={{ marginLeft: 8 }}>{statusBadge("info", "Read-only")}</span>
          </div>
          {conn?.init_error ? (
            <div className="callout danger" style={{ marginBottom: 12 }}>
              <strong>Connection error:</strong> {fmt(conn.init_error)}
            </div>
          ) : null}
          <div className="kv-list">
            <div className="kv"><span className="k">Data source</span><span className="v">{conn?.use_mock === false ? statusBadge("good", "REAL MT5 DATA") : statusBadge("warn", "MOCK / TEST DATA")}</span></div>
            <div className="kv"><span className="k">Source name</span><span className="v">{fmt(conn?.source ?? overview?.source)}</span></div>
            <div className="kv"><span className="k">Connection error</span><span className="v">{conn?.init_error ? fmt(conn.init_error) : "None"}</span></div>
            <div className="kv"><span className="k">Terminal</span><span className="v">{terminal ? `${fmt(terminal.name)} (build ${fmt(terminal.build)})` : "—"}</span></div>
            <div className="kv"><span className="k">Account</span><span className="v">{account ? `${fmt(account.login_masked)} @ ${fmt(account.server)}` : "—"}</span></div>
            <div className="kv"><span className="k">Account type</span><span className="v">{account ? (account.is_demo ? "Demo" : "Live") : "—"}</span></div>
            <div className="kv"><span className="k">Balance / Equity</span><span className="v">{account ? `${fmtNum(account.balance)} / ${fmtNum(account.equity)} ${fmt(account.currency, "")}` : "—"}</span></div>
            <div className="kv"><span className="k">Leverage</span><span className="v">{account ? `1:${fmt(account.leverage)}` : "—"}</span></div>
          </div>
        </section>

        <section className="card span-4">
          <h2>What’s happening now</h2>
          <p className="card-sub">A plain-English summary.</p>
          <div className={`callout ${staleCount > 0 ? "warn" : ""}`}>
            <strong>Status:</strong> {summaryMessage}
          </div>
          <div className="kv-list" style={{ marginTop: 14 }}>
            <div className="kv"><span className="k">Bot state</span><span className="v">{botState}</span></div>
            <div className="kv"><span className="k">Analysis cycles run</span><span className="v">{fmt(status?.cycles, "0")}</span></div>
            <div className="kv"><span className="k">Pairs ready to use</span><span className="v">{usableCount} / {(overview?.symbols ?? []).length || 7}</span></div>
            <div className="kv"><span className="k">Pairs with stale prices</span><span className="v">{staleCount}</span></div>
          </div>
          <p className="small muted" style={{ marginTop: 12 }}>
            “Stale” means the latest price is old. ForexPilot waits instead of using old prices.
          </p>
        </section>
      </div>

      <div className="grid">
        <section className="card span-8">
          <h2>Market prices (live from MT5 when connected)</h2>
          <p className="card-sub">These are the 7 currency pairs ForexPilot is watching. You don’t need to trade them yourself.</p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Pair</th>
                  <th>Broker symbol</th>
                  <th>Buy price (Ask)</th>
                  <th>Sell price (Bid)</th>
                  <th>Spread</th>
                  <th>Price time (UTC)</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {(overview?.symbols ?? []).length === 0 ? (
                  <tr><td colSpan={7} className="empty">No market data yet. Click “Refresh”.</td></tr>
                ) : (overview?.symbols ?? []).map((s: AnyObj) => {
                  const stale = !!s.stale;
                  const usable = !!s.usable;
                  return (
                    <tr key={s.symbol}>
                      <td><strong>{fmt(s.symbol)}</strong></td>
                      <td className="mono">{fmt(s.broker_symbol ?? s.symbol)}</td>
                      <td>{fmt(s.ask)}</td>
                      <td>{fmt(s.bid)}</td>
                      <td>{fmt(s.spread_points)} pts</td>
                      <td className="small">{fmt(s.quote_time_utc)}</td>
                      <td>
                        {usable ? statusBadge("good", "Ready") : stale ? statusBadge("warn", "Stale (waiting)") : statusBadge("bad", "Not ready")}
                        {s.error ? <div className="small muted" style={{ marginTop: 6 }}>{fmt(s.error)}</div> : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card span-4">
          <h2>Simple guide</h2>
          <p className="card-sub">How to read this page.</p>
          <ul className="help-list">
            <li><strong>Paper mode</strong> = practice only. No real trades.</li>
            <li><strong>MT5 connected</strong> = ForexPilot can read prices from your MT5 demo.</li>
            <li><strong>Stale</strong> = old price; the bot should wait.</li>
            <li><strong>WAIT</strong> = no good trade right now (this is normal).</li>
            <li><strong>Risk locked</strong> = safety limit reached; trading pauses.</li>
          </ul>
          <div className="callout" style={{ marginTop: 14 }}>
            <strong>Tip:</strong> If the market is closed, stale prices are expected. Try again when the market is open.
          </div>
        </section>
      </div>

      <div className="grid">
        <section className="card span-4">
          <h2>Risk protection</h2>
          <p className="card-sub">Limits that protect the account.</p>
          <div className="kv-list">
            <div className="kv"><span className="k">Paper equity</span><span className="v">{fmtNum(risk?.equity)} {fmt(account?.currency, "USD")}</span></div>
            <div className="kv"><span className="k">Daily result</span><span className="v">{fmtNum(risk?.daily_pnl)}</span></div>
            <div className="kv"><span className="k">Daily loss used</span><span className="v">{fmt(risk?.daily_loss_pct)}</span></div>
            <div className="kv"><span className="k">Max daily loss</span><span className="v">{fmt(risk?.max_daily_loss)}</span></div>
            <div className="kv"><span className="k">Risk per trade</span><span className="v">{fmt(risk?.risk_per_trade)}</span></div>
            <div className="kv"><span className="k">Open paper positions</span><span className="v">{fmt(risk?.open_positions, "0")}</span></div>
          </div>
        </section>

        <section className="card span-4">
          <h2>Market mood (regimes)</h2>
          <p className="card-sub">A simple label for current market behavior.</p>
          <div className="table-wrap">
            <table style={{ minWidth: 0 }}>
              <thead><tr><th>Pair</th><th>Mood</th><th>Confidence</th></tr></thead>
              <tbody>
                {(regimes?.regimes ?? []).length === 0 ? (
                  <tr><td colSpan={3} className="empty">No regime data yet.</td></tr>
                ) : (regimes?.regimes ?? []).map((r: AnyObj) => (
                  <tr key={r.symbol}>
                    <td><strong>{fmt(r.symbol)}</strong></td>
                    <td>{friendlyRegime(fmt(r.regime))}</td>
                    <td>{fmt(r.confidence)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card span-4">
          <h2>Open paper positions</h2>
          <p className="card-sub">Simulated trades that are currently open.</p>
          {(positions?.open ?? []).length === 0 ? (
            <div className="empty">No open paper positions. This is normal when there is no safe setup.</div>
          ) : (
            <div className="table-wrap">
              <table style={{ minWidth: 0 }}>
                <thead><tr><th>Pair</th><th>Direction</th><th>Lots</th><th>Entry</th></tr></thead>
                <tbody>
                  {(positions.open ?? []).map((p: AnyObj) => (
                    <tr key={p.position_id}>
                      <td><strong>{fmt(p.symbol)}</strong></td>
                      <td>{fmt(p.direction)}</td>
                      <td>{fmt(p.lots)}</td>
                      <td>{fmt(p.entry_price)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>

      <div className="grid">
        <section className="card span-7">
          <h2>Recent decisions</h2>
          <p className="card-sub">What ForexPilot decided recently. “WAIT” is a safe and normal decision.</p>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Time/ID</th><th>Pair</th><th>Decision</th><th>Direction</th><th>Reason</th></tr></thead>
              <tbody>
                {(decisions?.decisions ?? []).length === 0 ? (
                  <tr><td colSpan={5} className="empty">No decisions yet. Click “Check market now (paper)”.</td></tr>
                ) : (decisions?.decisions ?? []).map((d: AnyObj) => {
                  const reason = (d.rejection_reasons ?? []).join("; ") || d.exit_reason || "—";
                  return (
                    <tr key={d.decision_id}>
                      <td className="mono" title={fmt(d.decision_id)}>{shortId(d.decision_id)}</td>
                      <td><strong>{fmt(d.symbol)}</strong></td>
                      <td>{decisionBadge(fmt(d.status))}</td>
                      <td>{fmt(d.direction)}</td>
                      <td className="small">{friendlyReason(reason)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card span-5">
          <h2>Paper trade history</h2>
          <p className="card-sub">Closed simulated trades (no real money).</p>
          <div className="table-wrap">
            <table style={{ minWidth: 0 }}>
              <thead><tr><th>Pair</th><th>Direction</th><th>Result</th><th>Reason</th></tr></thead>
              <tbody>
                {(history?.trades ?? []).length === 0 ? (
                  <tr><td colSpan={4} className="empty">No closed paper trades yet.</td></tr>
                ) : (history?.trades ?? []).map((t: AnyObj) => {
                  const pnl = Number(t.realized_pnl);
                  const pnlText = t.realized_pnl == null ? "—" : `${pnl > 0 ? "+" : ""}${fmtNum(t.realized_pnl)}`;
                  return (
                    <tr key={t.position_id}>
                      <td><strong>{fmt(t.symbol)}</strong></td>
                      <td>{fmt(t.direction)}</td>
                      <td style={{ color: pnl > 0 ? "#187a50" : pnl < 0 ? "#c03937" : undefined, fontWeight: 600 }}>{pnlText}</td>
                      <td className="small">{fmt(t.exit_reason)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <div className="grid">
        <section className="card span-12">
          <h2>Latest market check result</h2>
          <p className="card-sub">
            When you click <strong>“Check market now (paper)”</strong>, ForexPilot scans the market and logs its decision.
            This does <strong>not</strong> place real trades.
          </p>
          {signalResult ? (
            <details>
              <summary>Show technical details (for advanced users)</summary>
              <pre>{JSON.stringify(signalResult, null, 2)}</pre>
            </details>
          ) : (
            <div className="empty">No manual check run yet. Click “Check market now (paper)”.</div>
          )}
        </section>
      </div>

      {showGuide && (
        <div className="modal-backdrop" onMouseDown={() => setShowGuide(false)}>
          <div
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="guide-title"
            onMouseDown={(e) => e.stopPropagation()}
          >
            <div className="modal-head">
              <div>
                <p className="eyebrow">Ask ForexPilot</p>
                <h2 id="guide-title">What I am doing and how I trade</h2>
                <p className="card-sub">This explanation uses the data currently shown on the dashboard.</p>
              </div>
              <button className="icon-btn" onClick={() => setShowGuide(false)} type="button" aria-label="Close explanation">
                ×
              </button>
            </div>

            <h3>What I am doing right now</h3>
            <ul className="guide-list">
              {activityLines.map((line, idx) => <li key={idx}>{line}</li>)}
            </ul>

            <h3>How a paper trade happens</h3>
            <ol className="guide-steps">
              <li><strong>Read the market:</strong> I read bid/ask prices and M15, H1 and H4 candles from MT5 when connected. If MT5 is not connected, the dashboard clearly marks data as mock/test data.</li>
              <li><strong>Check data quality:</strong> I only use finished candles. If a price is stale, missing, or the spread is too high, I skip the idea and record a WAIT.</li>
              <li><strong>Look for setups:</strong> Two strategies look for trend continuation or range reversal. Most of the time there is no clear setup, so WAIT is normal.</li>
              <li><strong>Optional checks:</strong> ML and AI may give an opinion only if enabled. If they are unsure, they abstain; they cannot place trades or override risk.</li>
              <li><strong>Independent risk check:</strong> The risk engine checks 0.5% risk per trade, the 2% daily loss limit, exposure and duplicate ideas. It can reject any idea.</li>
              <li><strong>Paper execution only:</strong> If everything passes, the PaperBroker records a simulated trade. No order is sent to MT5 or any real broker.</li>
              <li><strong>Monitor and log:</strong> I watch open paper positions for stop-loss, take-profit and time exits, then log the result in the history table.</li>
            </ol>

            <h3>What I will not do</h3>
            <ul className="guide-list">
              <li>I will not place real orders. Real trading stays off.</li>
              <li>I will not use old prices or silently fill missing candles.</li>
              <li>I will not let AI, strategies, or the dashboard bypass the risk engine.</li>
            </ul>

            <div className="callout">
              <strong>Simple version:</strong> I look for safe practice trades, but I often wait. Even a paper trade must pass safety checks first.
            </div>
          </div>
        </div>
      )}

      <p className="footer-note">
        ForexPilot is in <strong>paper mode</strong>. It reads MT5 market data when available, but it does not place real orders.
        {conn?.init_error ? ` MT5 connection error: ${conn.init_error}` : ""}
      </p>
    </main>
  );
}

function friendlyRegime(regime: string) {
  const map: Record<string, string> = {
    BULLISH_TREND: "Uptrend (rising)",
    BEARISH_TREND: "Downtrend (falling)",
    SIDEWAYS: "Sideways (ranging)",
    HIGH_VOLATILITY: "Very volatile (choppy)",
    LOW_VOLATILITY: "Quiet / low movement",
    UNCERTAIN: "Unclear",
  };
  return map[regime] || regime;
}

function friendlyReason(reason: string) {
  if (!reason || reason === "—") return "—";
  const r = reason.toLowerCase();
  if (r.includes("stale")) return "Price data is old, so ForexPilot waited for safety.";
  if (r.includes("spread")) return "Trading cost (spread) was too high.";
  if (r.includes("no trade") || r.includes("wait")) return "No safe trade setup right now.";
  if (r.includes("risk")) return "Blocked by risk protection rules.";
  return reason;
}

function decisionBadge(status: string) {
  const s = status.toUpperCase();
  if (s.includes("EXECUTED") || s.includes("APPROVED") || s.includes("OPEN")) return statusBadge("good", status);
  if (s.includes("REJECT") || s.includes("ERROR") || s.includes("FAILED") || s.includes("BLOCK")) return statusBadge("bad", status);
  if (s.includes("WAIT") || s.includes("SKIP") || s.includes("NO")) return statusBadge("warn", status);
  return statusBadge("info", status);
}
