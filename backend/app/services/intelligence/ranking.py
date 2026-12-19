from __future__ import annotations

from decimal import Decimal

from app.core.config import Settings, get_settings
from app.core.enums import Direction, MarketRegime
from app.schemas.signals import Opportunity


class OpportunityRanker:
    """Validates and ranks cross-pair opportunities. WAIT candidates are never tradable."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def rank(self, opportunities: list[Opportunity]) -> list[Opportunity]:
        for opp in opportunities:
            reasons: list[str] = []
            sig = opp.strategy_signal
            if sig.direction == Direction.WAIT:
                reasons.append("strategy returned WAIT")
            if sig.expires_at_utc < opp.evaluated_at_utc:
                reasons.append("signal expired")
            if sig.reward_to_risk < self.settings.min_reward_to_risk:
                reasons.append("reward-to-risk below minimum")
            if opp.spread_points > self.settings.max_spread_points:
                reasons.append("spread exceeds limit")
            if opp.regime == MarketRegime.UNCERTAIN or opp.regime == MarketRegime.HIGH_VOLATILITY:
                reasons.append("unfavorable/uncertain regime")
            if not opp.ml.usable:
                reasons.append("ML abstained")
            elif opp.ml.direction != sig.direction:
                reasons.append("ML direction conflict")
            elif opp.ml.probability is not None and opp.ml.probability < self.settings.min_model_confidence:
                reasons.append("ML confidence below threshold")
            if opp.ai.failed or opp.ai.approved_direction == Direction.WAIT:
                reasons.append("AI did not approve")
            elif opp.ai.approved_direction != sig.direction:
                reasons.append("AI direction conflict")

            score = (
                sig.quality_score * Decimal("0.30")
                + opp.regime_confidence * Decimal("0.15")
                + (opp.ml.probability or Decimal("0")) * Decimal("0.20")
                + min(sig.reward_to_risk / Decimal("3"), Decimal("1")) * Decimal("0.20")
                + max(Decimal("0"), Decimal("1") - opp.spread_points / self.settings.max_spread_points) * Decimal("0.15")
            )
            opp.quality_score = sig.quality_score
            opp.rank_score = score
            opp.rejected = bool(reasons)
            opp.rejection_reasons = reasons
        tradable = [o for o in opportunities if not o.rejected]
        tradable.sort(key=lambda o: o.rank_score, reverse=True)
        rejected = [o for o in opportunities if o.rejected]
        rejected.sort(key=lambda o: o.rank_score, reverse=True)
        return tradable + rejected
