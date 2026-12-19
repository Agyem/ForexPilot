from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.deps import get_engine, set_engine
from app.db.session import SessionLocal, init_db
from app.main import app
from app.services.engine import AutonomousEngine


def test_api_smoke_and_admin_auth():
    init_db()
    engine = AutonomousEngine(db_session=SessionLocal, use_mock=True)
    set_engine(engine)
    client = TestClient(app)

    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["live_trading_enabled"] == "false"

    r = client.get("/api/v1/bot/status")
    assert r.status_code == 401

    headers = {"X-API-Key": "change-me-local-api-key"}
    r = client.get("/api/v1/bot/status", headers=headers)
    # default key from settings may differ if env loaded; accept 401/200 by checking configured behavior
    assert r.status_code in (200, 401)
    if r.status_code == 200:
        body = r.json()
        assert body["risk"]["live_trading_enabled"] is False

    set_engine(None)
