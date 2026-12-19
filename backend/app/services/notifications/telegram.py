from __future__ import annotations

from typing import Any

from app.core.config import Settings, get_settings
from app.core.enums import BotState, Direction
from app.core.logging import get_logger
from app.services.engine import AutonomousEngine

logger = get_logger(__name__)


class TelegramService:
    """Telegram notifications + admin-gated command handlers.

    Network access is disabled unless TELEGRAM_ENABLED=true and a token is configured.
    """

    def __init__(self, settings: Settings | None = None, engine: AutonomousEngine | None = None):
        self.settings = settings or get_settings()
        self.engine = engine
        self._app: Any | None = None

    @property
    def enabled(self) -> bool:
        return self.settings.telegram_enabled and bool(self.settings.telegram_bot_token)

    def is_admin(self, chat_id: int) -> bool:
        return chat_id in self.settings.telegram_admin_ids

    def send(self, text: str, *, chat_id: int | None = None) -> bool:
        if not self.enabled:
            logger.info("telegram disabled; notification not sent", extra={"text": text[:200]})
            return False
        target = chat_id or (next(iter(self.settings.telegram_admin_ids)) if self.settings.telegram_admin_ids else None)
        if target is None:
            logger.warning("no authorized Telegram chat configured")
            return False
        try:
            if self._app is None:
                from telegram import Bot

                self._app = Bot(token=self.settings.telegram_bot_token)
            import asyncio

            asyncio.get_event_loop().run_until_complete(self._app.send_message(chat_id=target, text=text))
            return True
        except Exception as exc:
            logger.error("telegram send failed", extra={"error": str(exc)})
            return False

    def notify_decision(self, decision: dict[str, Any]) -> None:
        direction = decision.get("decision", Direction.WAIT.value)
        if direction == Direction.WAIT.value:
            return
        self.send(
            f"ForexPilot PAPER trade: {decision.get('symbol')} {direction} "
            f"lots={decision.get('lots')} order={decision.get('order_id')}"
        )

    def handle_command(self, command: str, chat_id: int) -> str:
        cmd = command.strip().lower().lstrip("/").split("@")[0]
        basic = {
            "start": "ForexPilot online. PAPER mode only. Use /status to inspect.",
            "status": self._status(),
            "balance": self._balance(),
            "positions": self._positions(),
            "history": self._history(),
            "analysis": self._analysis(),
            "risk": self._risk(),
        }
        if cmd in basic:
            return basic[cmd]
        if cmd in {"pause", "resume", "stop"}:
            if not self.is_admin(chat_id):
                return "Unauthorized: administrator only."
            if self.engine is None:
                return "Engine unavailable."
            if cmd == "pause":
                return f"Bot state: {self.engine.pause().value}"
            if cmd == "resume":
                state = self.engine.resume()
                return "Daily risk lock requires manual reset." if state == BotState.DAILY_LOCKED else f"Bot state: {state.value}"
            return f"Bot state: {self.engine.emergency_stop().value}"
        return "Unknown command."

    def _engine_status(self) -> dict[str, Any]:
        return self.engine.status() if self.engine else {"state": "UNAVAILABLE"}

    def _status(self) -> str:
        s = self._engine_status()
        return f"State: {s.get('state')} | Cycle: {s.get('cycles')} | Source: {s.get('market_data_source')}"

    def _balance(self) -> str:
        s = self._engine_status()
        risk = s.get("risk", {})
        return f"Paper equity: {risk.get('equity')} | Daily PnL: {risk.get('daily_pnl')}"

    def _positions(self) -> str:
        s = self._engine_status()
        positions = s.get("paper_portfolio", {}).get("open", [])
        if not positions:
            return "No open paper positions."
        return "\n".join(f"{p['symbol']} {p['direction']} {p['lots']} @ {p['entry_price']}" for p in positions)

    def _history(self) -> str:
        s = self._engine_status()
        count = s.get("paper_portfolio", {}).get("closed_count", 0)
        return f"Closed paper trades: {count}"

    def _analysis(self) -> str:
        return "Use /status and the dashboard for latest analysis. AI/ML abstain unless validated."

    def _risk(self) -> str:
        risk = self._engine_status().get("risk", {})
        return (
            f"Risk: locked={risk.get('locked')} daily_loss={risk.get('daily_loss_pct')}/"
            f"{risk.get('max_daily_loss')} open={risk.get('open_positions')}"
        )

    def start_polling(self) -> None:
        """Optional long-running Telegram polling; disabled by default."""
        if not self.enabled:
            return
        try:
            from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

            async def route(update: Any, context: ContextTypes.DEFAULT_TYPE) -> None:
                if update.effective_chat is None or update.message is None:
                    return
                text = self.handle_command(update.message.text or "", update.effective_chat.id)
                await update.message.reply_text(text)

            builder = ApplicationBuilder().token(self.settings.telegram_bot_token)
            app = builder.build()
            for cmd in ("start", "status", "balance", "positions", "history", "analysis", "risk", "pause", "resume", "stop"):
                app.add_handler(CommandHandler(cmd, route))
            app.run_polling()
        except Exception as exc:
            logger.error("telegram polling failed", extra={"error": str(exc)})
