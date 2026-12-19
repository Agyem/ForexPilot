from __future__ import annotations

from app.core.logging import configure_logging, get_logger
from app.db.session import init_db, sessionmaker
from app.services.engine import AutonomousEngine

logger = get_logger(__name__)

_engine: AutonomousEngine | None = None


def get_celery_app():
    from celery import Celery

    from app.core.config import get_settings

    settings = get_settings()
    app = Celery("forexpilot", broker=settings.celery_broker_url, backend=settings.celery_result_backend)
    app.conf.update(task_serializer="json", result_serializer="json", timezone="UTC", enable_utc=True)
    return app


celery_app = get_celery_app()


@celery_app.task(name="forexpilot.autonomous_cycle")
def autonomous_cycle() -> dict:
    global _engine
    configure_logging()
    init_db()
    if _engine is None:
        _engine = AutonomousEngine(db_session=sessionmaker)
        _engine.recover()
    return _engine.cycle()


@celery_app.task(name="forexpilot.monitor_positions")
def monitor_positions() -> list[dict]:
    global _engine
    if _engine is None:
        autonomous_cycle()
    assert _engine is not None
    return _engine.monitor_positions()
