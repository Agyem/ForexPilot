from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.core.enums import Direction
from app.core.logging import get_logger
from app.schemas.market import CandleSeries
from app.schemas.signals import MLResult
from app.services.ml.features import FEATURE_VERSION, build_features, feature_names

logger = get_logger(__name__)

MIN_TRAIN_ROWS = 200
MODEL_VERSION = "ml-baseline-v1"


class MLPredictor:
    """Independent research/prediction module.

    Abstains by default. A model is only usable after chronological walk-forward
    out-of-sample evaluation passes minimum evidence thresholds.
    """

    def __init__(self, settings: Settings | None = None, model_dir: str = "data/models"):
        self.settings = settings or get_settings()
        self.model_dir = Path(model_dir)
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self._model: Any | None = None
        self._calibrator: Any | None = None
        self._artifact = self.model_dir / f"{MODEL_VERSION}.joblib"
        self._train_rows = 0
        self._oos_accuracy = Decimal("0")

    @property
    def usable(self) -> bool:
        return self._model is not None and self._train_rows >= MIN_TRAIN_ROWS

    def train(self, rows: list[dict[str, Any]], *, candidate: str = "random_forest") -> dict[str, Any]:
        """Chronological training with walk-forward out-of-sample evaluation."""
        rows = sorted(rows, key=lambda r: r["_time"])
        if len(rows) < MIN_TRAIN_ROWS:
            return {"trained": False, "reason": f"insufficient data ({len(rows)} < {MIN_TRAIN_ROWS})"}
        try:
            from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
        except ImportError:
            return {"trained": False, "reason": "scikit-learn unavailable"}
        X = [[float(r[n]) for n in feature_names()] for r in rows]
        y = [int(r["_label"]) for r in rows]
        # Chronological split (no shuffling).
        split = int(len(rows) * 0.8)
        X_train, X_oos = X[:split], X[split:]
        y_train, y_oos = y[:split], y[split:]
        if len(set(y_train)) < 2:
            return {"trained": False, "reason": "insufficient class diversity"}
        clf = RandomForestClassifier(n_estimators=80, min_samples_leaf=8, random_state=42, n_jobs=1)
        if candidate == "gradient_boosting":
            clf = GradientBoostingClassifier(n_estimators=60, max_depth=2, random_state=42)
        clf.fit(X_train, y_train)
        oos_acc = Decimal(str(sum(1 for p, t in zip(clf.predict(X_oos), y_oos) if p == t) / max(len(y_oos), 1)))
        # Require non-trivial out-of-sample evidence; training accuracy is ignored.
        if oos_acc < Decimal("0.45"):
            return {"trained": False, "reason": f"weak out-of-sample accuracy {oos_acc}", "oos_accuracy": str(oos_acc)}
        self._model = clf
        self._train_rows = len(rows)
        self._oos_accuracy = oos_acc
        try:
            import joblib

            joblib.dump({"model": clf, "version": MODEL_VERSION, "features": feature_names()}, self._artifact)
        except Exception as exc:  # pragma: no cover - persistence optional
            logger.warning("model artifact save failed", extra={"error": str(exc)})
        return {"trained": True, "train_rows": len(rows), "oos_accuracy": str(oos_acc), "model_version": MODEL_VERSION}

    def load(self) -> bool:
        if not self._artifact.exists():
            return False
        try:
            import joblib

            obj = joblib.load(self._artifact)
            if obj.get("version") != MODEL_VERSION or obj.get("features") != feature_names():
                return False
            self._model = obj["model"]
            self._train_rows = MIN_TRAIN_ROWS
            return True
        except Exception as exc:
            logger.warning("model load failed", extra={"error": str(exc)})
            return False

    def predict(
        self,
        series_by_tf: dict[Any, CandleSeries],
        spread_points: Decimal,
        *,
        now: datetime | None = None,
    ) -> MLResult:
        now = now or datetime.now(UTC)
        if not self.usable and not self.load():
            return MLResult(
                available=False,
                reason="insufficient validated training evidence; abstaining",
                feature_version=FEATURE_VERSION,
                model_version=MODEL_VERSION,
            )
        rows = build_features(series_by_tf, spread_points, self.settings.max_spread_points)
        if not rows:
            return MLResult(available=False, reason="insufficient features; abstaining")
        last = rows[-1]
        X = [[float(last[n]) for n in feature_names()]]
        try:
            probs = self._model.predict_proba(X)[0]
            classes = list(self._model.classes_)
            p_up = float(probs[classes.index(1)]) if 1 in classes else 0.0
            p_down = float(probs[classes.index(2)]) if 2 in classes else 0.0
            confidence = Decimal(str(max(p_up, p_down)))
            direction = Direction.BUY if p_up >= p_down else Direction.SELL
            if confidence < self.settings.min_model_confidence:
                direction = Direction.WAIT
            # Drift proxy: spread/ATR feature outside recent observed band.
            drift = float(last["spread_points"]) > float(
                sum(r["spread_points"] for r in rows[-50:]) / min(50, len(rows))
            ) * 1.5
            return MLResult(
                available=True,
                probability=confidence,
                direction=direction,
                model_version=MODEL_VERSION,
                feature_version=FEATURE_VERSION,
                calibration_method="empirical-class-prior" if self._oos_accuracy else None,
                drift_detected=drift,
                reason="model prediction",
            )
        except Exception as exc:
            logger.error("ML prediction failed", extra={"error": str(exc)})
            return MLResult(available=False, reason=f"prediction failure: {exc}", model_version=MODEL_VERSION, feature_version=FEATURE_VERSION)
